-- A tempting rewrite: NOT IN instead of NOT EXISTS. It looks the same but returns nothing,
-- because parent_id is NULL on every question, and "x NOT IN (..., NULL)" is never true.
SELECT q.id, q.title
FROM posts AS q
WHERE q.post_type_id = 1
  AND q.tags LIKE '%<postgresql>%'
  AND q.creation_date >= '2024-01-01'
  AND q.id NOT IN (SELECT a.parent_id FROM posts AS a)
ORDER BY q.id;
