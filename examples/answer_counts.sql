-- How many answers each of a user's questions got.
SELECT q.id, q.title,
       (SELECT count(*) FROM posts AS a WHERE a.parent_id = q.id) AS answers
FROM posts AS q
WHERE q.owner_user_id = 10064 AND q.post_type_id = 1
ORDER BY q.id;
