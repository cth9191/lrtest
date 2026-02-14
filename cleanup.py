import logging
import drive_sync
import rag

logger = logging.getLogger(__name__)


def find_orphans() -> list[str]:
    """Compare synced doc IDs against current Drive files. Return orphan IDs."""
    synced_ids = drive_sync.get_synced_file_ids()
    drive_files = drive_sync.list_files()
    drive_ids = {f["id"] for f in drive_files}
    return [doc_id for doc_id in synced_ids if doc_id not in drive_ids]


async def remove_orphans() -> int:
    """Delete orphaned documents from LightRAG and update sync state."""
    orphans = find_orphans()
    if not orphans:
        logger.info("No orphans found")
        return 0

    state = drive_sync._load_sync_state()
    for doc_id in orphans:
        logger.info(f"Removing orphan: {doc_id}")
        try:
            await rag.delete_document(doc_id)
            state.pop(doc_id, None)
        except Exception as e:
            logger.error(f"Failed to remove orphan {doc_id}: {e}")

    drive_sync._save_sync_state(state)
    logger.info(f"Cleanup complete: {len(orphans)} orphan(s) removed")
    return len(orphans)
