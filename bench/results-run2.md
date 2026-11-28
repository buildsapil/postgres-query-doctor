Model for plain and doctor: `google:gemini-3.5-flash-lite`

| System | Fixed | Median speedup | Wrong rows | Helps only one value | Controls left alone | Index size | Model calls | Tokens | Seconds |
|---|---|---|---|---|---|---|---|---|---|
| reference | 13/13 | 192x | 0 | 0 | 3/3 | 96.8 MB | 0.0 | 0 | 0.0 |
| dexter | 7/13 | 176x | 0 | 0 | 3/3 | 52.7 MB | 0.0 | 0 | 0.2 |
| plain | 13/13 | 604x | 0 | 0 | 2/3 | 157.0 MB | 1.0 | 1,294 | 1.6 |
| doctor | 13/13 | 606x | 0 | 0 | 3/3 | 124.6 MB | 3.0 | 5,870 | 8.0 |

| Case | reference | dexter | plain | doctor |
|---|---|---|---|---|
| A user's 10 most-upvoted answers | 8.3x | no fix suggested | 9.1x | 8.5x |
| How many answers each of a user's questions got | 14,660x | 41.3x | 15,756x | 16,283x |
| Unanswered questions with a tag, asked since a date | 20.6x | no fix suggested | 24.3x | 24.9x |
| A user's 20 most recent comments | 468x | 122x | 655x | 627x |
| The comments on one post, oldest first | 443x | 483x | 604x | 606x |
| The edit history of one post | 7,927x | 7,585x | 1,119x | 935x |
| Which badges a user earned, and how often | 20.4x | 50.6x | 55.0x | 54.4x |
| Find a user by name, ignoring upper and lower case | 1,201x | no fix suggested | 944x | 1,043x |
| Users whose name starts with some text, best first | 192x | no fix suggested | 177x | 196x |
| The 20 newest questions | 1,098x | 803x | 9,364x | 609x |
| How many upvotes were cast in one month | 184x | 176x | 197x | 153x |
| A user's questions, with the id compared as text | 94.9x | no fix suggested | 878x | 1,268x |
| Posts a user wrote or last edited | 22.2x | no fix suggested | 14.3x | 36.4x |
| One post by its id (control) | left alone | left alone | left alone | left alone |
| The average length of every post (control) | left alone | left alone | left alone | left alone |
| Tags used more than 100 times (control) | left alone | left alone | unneeded change | left alone |
