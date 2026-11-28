-- A user's 10 most-upvoted answers.
SELECT p.id, count(*) AS upvotes
FROM posts AS p
JOIN votes AS v ON v.post_id = p.id AND v.vote_type_id = 2
WHERE p.owner_user_id = 1876 AND p.post_type_id = 2
GROUP BY p.id
ORDER BY upvotes DESC, p.id
LIMIT 10;
