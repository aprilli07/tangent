"""Which related topic would a reader click next? Learned from what Wikipedia's readers clicked.

The candidates are the topics closest in meaning to one a person knows. Many are good, and some only share
a word. Wikimedia publishes how many people went from each article to each other one, so a ranker can learn
from millions of real choices which of them people go on to. It says what readers in general do, not what one
person likes. `make next-click` trains and tests it; model.txt is the result, used by `POST /next-clicks`.
"""
