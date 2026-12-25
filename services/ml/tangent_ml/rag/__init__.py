"""Finds the passages of two full Wikipedia articles that explain how their topics connect.

The summaries alone often don't: 'Sfumato' and 'Chiaroscuro' are compared only further down. An article is
fetched the first time a bridge needs it, split into passages (articles.py), embedded and stored; the best
passages for the pair are then retrieved by meaning and by name (retrieve.py) and given to the LLM.
"""
