"""The boundary lift (docs/boundaries.md): Boundary and Endpoint nodes, and the DECLARES,
IMPLEMENTS, USES and GENERATES links from each side, rebuilt from the loaded runs' facts.

``rules`` is pure (records in, endpoints and links out); ``io`` reads run directories and
stub files and writes Neo4j; ``cli`` is ``cg-lift-boundaries``."""
