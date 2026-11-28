-- Unanswered PostgreSQL questions asked since 2024.
SELECT q.id, q.title
FROM posts AS q
WHERE q.post_type_id = 1
  AND q.tags LIKE '%<postgresql>%'
  AND q.creation_date >= '2024-01-01'
  AND NOT EXISTS (SELECT 1 FROM posts AS a WHERE a.parent_id = q.id)
ORDER BY q.id;
