# A pretend market (D-169)

**Everything here is made up.** No shop, product or search of a real person is in it. What real buyers
type comes from the founder later (`../golden_queries.template.csv`).

| Goods | Searches | Written by |
| --- | --- | --- |
| `goods.csv` (500) | `queries.csv` (300), `queries_held_back.csv` (200) | Three helpers who had not seen MarkX's list of words |
| `goods_new.csv` (150) | `queries_new.csv` (150) | A fourth |
| `goods_last.csv` (100) | `queries_last.csv` (102) | A fifth |

A third of the goods is named only in Amharic, a third only in English. `kind` and `family` are labels
for the test and never reach the search. `expected` names every right answer; `mistake` says that
one small typing mistake was made on purpose. `tests/api/test_d169_a_buyer_finds_it.py` reads them.
