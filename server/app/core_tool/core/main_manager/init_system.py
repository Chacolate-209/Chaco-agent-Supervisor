"""Knowledge-system initialization and shutdown."""

import logging

from server.app.core_tool.core.main_manager.resource_manager import resource_manager

logger = logging.getLogger(__name__)


def init_knowledge_system():
    logger.info("=" * 50)
    logger.info("Initializing knowledge system...")
    logger.info("=" * 50)

    try:
        logger.info("[1/4] Init embedded search resources...")
        resource_manager.get_encoder()
        from server.app.core_tool.core.main_manager.vector_store import local_search_index

        logger.info("Local search ready: %s", local_search_index.vector_backend)

        from server.app.core_tool.core.main_manager.consistency_checker import consistency_checker

        logger.info("[2/4] Start consistency checker...")
        consistency_checker.schedule_check(interval_hours=24)
        logger.info("Consistency checker scheduled")

        logger.info("[3/4] Daily relation extraction integrated with DailyRefreshManager")

        logger.info("[4/4] Initial consistency check...")
        result = consistency_checker.check_consistency()
        if result["missing_in_vector"] or result["pending_transactions"]:
            logger.warning(
                "Data inconsistency found: missing vectors %s, pending transactions %s",
                len(result["missing_in_vector"]),
                len(result["pending_transactions"]),
            )
            repair_result = consistency_checker.auto_repair(result)
            logger.info(
                "Repair done: repaired %s, failed %s",
                repair_result["repaired"],
                repair_result["failed"],
            )
        else:
            logger.info("Consistency check passed")

        logger.info("Knowledge system initialized")
        return True
    except Exception as exc:
        logger.exception("Knowledge system init failed: %s", exc)
        return False


def shutdown_knowledge_system():
    logger.info("Shutting down knowledge system...")
    try:
        from server.app.core_tool.core.main_manager.daily_relation_extractor import daily_relation_extractor

        daily_relation_extractor.stop_scheduler()
        resource_manager.cleanup()
        logger.info("Knowledge system stopped")
    except Exception as exc:
        logger.error("Knowledge system shutdown failed: %s", exc)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    if init_knowledge_system():
        try:
            import time

            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            shutdown_knowledge_system()
