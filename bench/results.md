Model for plain and doctor: `google:gemini-3.5-flash-lite`

| System | Fixed | Median speedup | Wrong rows | Helps only one value | Controls left alone | Index size | Model calls | Tokens | Seconds |
|---|---|---|---|---|---|---|---|---|---|
| reference | 13/13 | 192x | 0 | 0 | 3/3 | 96.8 MB | 0.0 | 0 | 0.0 |
| dexter | 7/13 | 176x | 0 | 0 | 3/3 | 52.7 MB | 0.0 | 0 | 0.2 |
| plain | 12/13 | 653x | 0 | 0 | 2/3 | 150.4 MB | 1.0 | 1,292 | 1.6 |
| doctor | 13/13 | 288x | 0 | 0 | 3/3 | 125.0 MB | 2.8 | 5,407 | 7.3 |

| Case | reference | dexter | plain | doctor |
|---|---|---|---|---|
| A user's 10 most-upvoted answers | 8.3x | no fix suggested | 9.5x | 8.4x |
| How many answers each of a user's questions got | 14,660x | 41.3x | 16,098x | 41.5x |
| Unanswered questions with a tag, asked since a date | 20.6x | no fix suggested | not faster enough (1.8x) | 25.0x |
| A user's 20 most recent comments | 468x | 122x | 717x | 637x |
| The comments on one post, oldest first | 443x | 483x | 589x | 564x |
| The edit history of one post | 7,927x | 7,585x | 9,932x | 8,705x |
| Which badges a user earned, and how often | 20.4x | 50.6x | 54.7x | 54.9x |
| Find a user by name, ignoring upper and lower case | 1,201x | no fix suggested | 944x | 1,384x |
| Users whose name starts with some text, best first | 192x | no fix suggested | 297x | 288x |
| The 20 newest questions | 1,098x | 803x | 1,094x | 894x |
| How many upvotes were cast in one month | 184x | 176x | 182x | 179x |
| A user's questions, with the id compared as text | 94.9x | no fix suggested | 939x | 1,139x |
| Posts a user wrote or last edited | 22.2x | no fix suggested | 13.2x | 21.6x |
| One post by its id (control) | left alone | left alone | left alone | left alone |
| The average length of every post (control) | left alone | left alone | left alone | left alone |
| Tags used more than 100 times (control) | left alone | left alone | unneeded change | left alone |
