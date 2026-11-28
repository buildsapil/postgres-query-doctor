"""Load a Stack Exchange data dump (one XML file per table) into Postgres.

Tables get a primary key and nothing else, like an app where nobody added the
indexes its queries need. Finding those missing indexes is the doctor's job.
"""

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import LiteralString

import psycopg
from psycopg import sql


@dataclass(frozen=True)
class Table:
    name: LiteralString
    xml_file: str
    # XML attribute -> Postgres type, in column order. The first column is the primary key.
    columns: dict[str, LiteralString]

    @property
    def column_names(self) -> list[str]:
        return [snake_case(attribute) for attribute in self.columns]


# Columns are the ones present in the 2025-03-31 dump; see sede-and-data-dump-schema.md inside it.
TABLES: tuple[Table, ...] = (
    Table(
        "users",
        "Users.xml",
        {
            "Id": "integer",
            "Reputation": "integer",
            "CreationDate": "timestamptz",
            "DisplayName": "text",
            "LastAccessDate": "timestamptz",
            "WebsiteUrl": "text",
            "Location": "text",
            "AboutMe": "text",
            "Views": "integer",
            "UpVotes": "integer",
            "DownVotes": "integer",
            "AccountId": "integer",
        },
    ),
    Table(
        "posts",
        "Posts.xml",
        {
            "Id": "integer",
            "PostTypeId": "smallint",
            "AcceptedAnswerId": "integer",
            "ParentId": "integer",
            "CreationDate": "timestamptz",
            "Score": "integer",
            "ViewCount": "integer",
            "Body": "text",
            "OwnerUserId": "integer",
            "OwnerDisplayName": "text",
            "LastEditorUserId": "integer",
            "LastEditorDisplayName": "text",
            "LastEditDate": "timestamptz",
            "LastActivityDate": "timestamptz",
            "Title": "text",
            "Tags": "text",
            "AnswerCount": "integer",
            "CommentCount": "integer",
            "ClosedDate": "timestamptz",
            "CommunityOwnedDate": "timestamptz",
            "ContentLicense": "text",
        },
    ),
    Table(
        "votes",
        "Votes.xml",
        {
            "Id": "integer",
            "PostId": "integer",
            "VoteTypeId": "smallint",
            "UserId": "integer",
            "CreationDate": "timestamptz",
            "BountyAmount": "integer",
        },
    ),
    Table(
        "comments",
        "Comments.xml",
        {
            "Id": "integer",
            "PostId": "integer",
            "Score": "integer",
            "Text": "text",
            "CreationDate": "timestamptz",
            "UserDisplayName": "text",
            "UserId": "integer",
            "ContentLicense": "text",
        },
    ),
    Table(
        "badges",
        "Badges.xml",
        {
            "Id": "integer",
            "UserId": "integer",
            "Name": "text",
            "Date": "timestamptz",
            "Class": "smallint",
            "TagBased": "boolean",
        },
    ),
    Table(
        "post_history",
        "PostHistory.xml",
        {
            "Id": "integer",
            "PostHistoryTypeId": "smallint",
            "PostId": "integer",
            "RevisionGUID": "uuid",
            "CreationDate": "timestamptz",
            "UserId": "integer",
            "UserDisplayName": "text",
            "Comment": "text",
            "Text": "text",
            "ContentLicense": "text",
        },
    ),
    Table(
        "post_links",
        "PostLinks.xml",
        {
            "Id": "integer",
            "CreationDate": "timestamptz",
            "PostId": "integer",
            "RelatedPostId": "integer",
            "LinkTypeId": "smallint",
        },
    ),
    Table(
        "tags",
        "Tags.xml",
        {
            "Id": "integer",
            "TagName": "text",
            "Count": "integer",
            "ExcerptPostId": "integer",
            "WikiPostId": "integer",
        },
    ),
)


def snake_case(name: str) -> str:
    """PostTypeId -> post_type_id, RevisionGUID -> revision_guid."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()


def iter_rows(path: Path, attributes: Sequence[str]) -> Iterator[tuple[str | None, ...]]:
    """Yield one tuple per <row> element. A missing attribute means NULL, so it becomes None."""
    events = ET.iterparse(path, events=("start", "end"))
    _, root = next(events)
    for event, element in events:
        if event == "end" and element.tag == "row":
            yield tuple(element.get(attribute) for attribute in attributes)
            root.clear()  # Drop parsed rows so memory stays flat on multi-GB files.


def load_table(conn: psycopg.Connection, table: Table, data_dir: Path) -> int:
    """(Re)create one table from its XML file and return the number of rows loaded."""
    table_id = sql.Identifier(table.name)
    column_ids = [sql.Identifier(name) for name in table.column_names]
    column_defs = sql.SQL(", ").join(
        sql.SQL("{} {}").format(column_id, sql.SQL(pg_type))
        for column_id, pg_type in zip(column_ids, table.columns.values(), strict=True)
    )

    with conn.transaction():
        conn.execute("SET LOCAL TIME ZONE 'UTC'")  # Dump timestamps are UTC without an offset.
        conn.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(table_id))
        conn.execute(sql.SQL("CREATE TABLE {} ({})").format(table_id, column_defs))

        rows = 0
        copy_stmt = sql.SQL("COPY {} ({}) FROM STDIN").format(
            table_id, sql.SQL(", ").join(column_ids)
        )
        # Values stay as the XML's strings; Postgres parses them into each column's type.
        with conn.cursor() as cur, cur.copy(copy_stmt) as copy:
            for row in iter_rows(data_dir / table.xml_file, list(table.columns)):
                copy.write_row(row)
                rows += 1

        # Added after the bulk load: building the index once beats updating it for every row.
        conn.execute(sql.SQL("ALTER TABLE {} ADD PRIMARY KEY ({})").format(table_id, column_ids[0]))
        conn.execute(sql.SQL("ANALYZE {}").format(table_id))
    return rows
