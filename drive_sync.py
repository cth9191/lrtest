import io
import json
import os
import logging

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

import config
import rag

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
SYNC_STATE_FILE = os.path.join(config.LIGHTRAG_WORKING_DIR, "sync_state.json")


def _get_drive_service():
    # Support both a file path and inline JSON (for Railway/cloud deploys)
    sa_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
    if sa_json:
        info = json.loads(sa_json)
        creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    else:
        creds = service_account.Credentials.from_service_account_file(
            config.GOOGLE_SERVICE_ACCOUNT_FILE, scopes=SCOPES
        )
    return build("drive", "v3", credentials=creds)


def _load_sync_state() -> dict:
    if os.path.exists(SYNC_STATE_FILE):
        with open(SYNC_STATE_FILE) as f:
            return json.load(f)
    return {}


def _save_sync_state(state: dict):
    os.makedirs(os.path.dirname(SYNC_STATE_FILE), exist_ok=True)
    with open(SYNC_STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def list_files(folder_id: str | None = None) -> list[dict]:
    service = _get_drive_service()
    folder = folder_id or config.GOOGLE_DRIVE_FOLDER_ID
    results = (
        service.files()
        .list(
            q=f"'{folder}' in parents and trashed = false",
            fields="files(id, name, mimeType, modifiedTime)",
        )
        .execute()
    )
    return results.get("files", [])


def download_file(file_id: str, mime_type: str) -> str:
    service = _get_drive_service()

    # Google Docs → export as plain text; other files → download directly
    if mime_type == "application/vnd.google-apps.document":
        request = service.files().export_media(fileId=file_id, mimeType="text/plain")
    else:
        request = service.files().get_media(fileId=file_id)

    buffer = io.BytesIO()
    downloader = MediaIoBaseDownload(buffer, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()

    return buffer.getvalue().decode("utf-8", errors="replace")


async def sync_new_files():
    files = list_files()
    state = _load_sync_state()
    synced = 0

    for f in files:
        file_id = f["id"]
        modified = f["modifiedTime"]

        # Skip if already synced and not modified
        if file_id in state and state[file_id] == modified:
            continue

        logger.info(f"Syncing file: {f['name']} ({file_id})")
        try:
            text = download_file(file_id, f["mimeType"])
            if text.strip():
                # If updating, delete old version first
                if file_id in state:
                    await rag.delete_document(file_id)
                await rag.insert_document(text, doc_id=file_id)
                state[file_id] = modified
                synced += 1
        except Exception as e:
            logger.error(f"Failed to sync {f['name']}: {e}")

    _save_sync_state(state)
    logger.info(f"Sync complete: {synced} file(s) ingested")
    return synced


def get_synced_file_ids() -> set:
    return set(_load_sync_state().keys())
