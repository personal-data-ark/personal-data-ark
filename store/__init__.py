"""The data store: schemas (bronze, silver, gold, errands, gateway), the catalog, and the
connection helpers for development and tests. See store/README.md."""

# The comment the store's first start puts on the user's own database (store/initdb/10_create.sh
# holds the same words). What writes the user's data (the sources' own run, the page's server)
# writes only a database carrying it; a store made before the mark existed gets it from the one
# line in store/README.md. The demo's database carries demo.files.DEMO_DATABASE_MARK instead.
USER_DATABASE_MARK = "personal-data-ark: the user's own database"
