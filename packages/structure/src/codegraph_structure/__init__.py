"""The structure step: facts about files computed from the links already loaded, with no model.

After a load, ``cg-structure`` gives every source file the number of files that use it, its size
and its cluster, and writes one ``:Cluster`` per group (``rules.py``; reading and writing in
``neo4j_io.py``). Derived from facts a load replaces, so it runs again after every load.
"""
