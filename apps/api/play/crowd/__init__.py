"""Many people at the same moment, on the rehearsal of the production stack (D-170).

`seed.py` runs inside the API's container and fills the shelves; `visit.py` is the crowd: it runs
outside the server's share of memory and processor, one thread for each person, and asks for what
a browser asks for; `check.py` runs inside again, and lays what the people saw beside the database.
`infra/production/rehearsal/crowd.sh` puts them together.
"""
