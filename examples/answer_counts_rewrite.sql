-- Same answer, but the answers are read once and joined, instead of once per question.
SELECT q.id, q.title, count(a.id) AS answers
FROM posts AS q
LEFT JOIN posts AS a ON a.parent_id = q.id
WHERE q.owner_user_id = 10064 AND q.post_type_id = 1
GROUP BY q.id, q.title
ORDER BY q.id;
