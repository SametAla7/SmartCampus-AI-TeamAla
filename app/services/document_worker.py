"""Application background loop for document indexing and chat-memory expiry."""

import asyncio
import logging

from app.core.config import settings
from app.db.session import SessionLocal
from app.services.conversation_service import expire_old_conversations
from app.services.document_indexing_service import process_next_document_sync_job

logger = logging.getLogger(__name__)


async def run_background_maintenance() -> None:
    cleanup_interval = max(int(settings.CHAT_MEMORY_CLEANUP_INTERVAL_SECONDS), 60)
    poll_interval = max(float(settings.DOCUMENT_SYNC_POLL_SECONDS), 0.25)
    next_cleanup = 0.0
    while True:
        now = asyncio.get_running_loop().time()
        if now >= next_cleanup:
            db = SessionLocal()
            try:
                expire_old_conversations(db)
            except Exception:
                db.rollback()
                logger.exception("Conversation memory expiration failed")
            finally:
                db.close()
            next_cleanup = now + cleanup_interval

        try:
            processed = await asyncio.to_thread(process_next_document_sync_job)
        except Exception:
            processed = False
            logger.exception("Document indexing worker iteration failed")
        if not processed:
            await asyncio.sleep(poll_interval)
