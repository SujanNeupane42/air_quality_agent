from .. import config

ID = None          # conversation name = docker container name = folder name under conversation_dir
WORKSPACE = None   # that folder on this machine = the sandbox's /workspace


def use(conversation_id):
    """Switch to a conversation (None = none loaded)."""
    global ID, WORKSPACE
    ID = conversation_id
    WORKSPACE = config.CONV_DIR / conversation_id if conversation_id else None
