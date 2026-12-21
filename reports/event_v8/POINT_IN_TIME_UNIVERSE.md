# Point-in-time universe

The 121-name book was not selected from 2016 information alone. Several names, including TSLA, DOW and AMD, have Wikipedia date-added fields after 2016-01-04. Using those names before their addition dates is a point-in-time defect inside the survivor list.

V8_2 drops 44 candidate events and 17 funded lots under the date-added filter. That test does not restore former index members.

A full historical S&P 500 reconstruction would also need prices and delisting proceeds for names that left the index. Those data are not in the local caches. Expanding to a reconstructed index is therefore `DATA_BLOCKED`.

Membership filtering on the original 121 names and index expansion are different experiments. Only the first was scored, and only as a sensitivity test.
