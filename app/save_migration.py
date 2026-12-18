"""Stand-in for the OpenOrbit server's save_migration.py: client_patch.py reads its install marker through migrate_obj (old Turkish keys);
the OpenOrbit client only ever writes the English keys."""


def migrate_obj(o):
    return o
