import asyncio
import unittest
from unittest.mock import AsyncMock, Mock

from plexguard import Controller
from plexguard.TelegramNotificationService import TelegramNotificationService


class FakeRequest:
    def __init__(self, data):
        self.data = data

    async def json(self):
        return self.data


class WebhookEndpointSafetyTests(unittest.TestCase):
    def test_imported_test_does_not_run_cleaner_or_notifier(self):
        original_cleaner = Controller.torrent_cleaner
        original_notifier = Controller.telegram_notifier
        Controller.torrent_cleaner = Mock()
        Controller.telegram_notifier = Mock()
        Controller.telegram_notifier.process_imported = AsyncMock()
        try:
            response = asyncio.run(Controller.imported(FakeRequest({"eventType": "Test"})))

            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.background)
            Controller.torrent_cleaner.clean_torrents.assert_not_called()
            Controller.telegram_notifier.process_imported.assert_not_called()
        finally:
            Controller.torrent_cleaner = original_cleaner
            Controller.telegram_notifier = original_notifier

    def test_real_import_is_scheduled_in_background(self):
        original_cleaner = Controller.torrent_cleaner
        original_notifier = Controller.telegram_notifier
        Controller.torrent_cleaner = Mock()
        Controller.telegram_notifier = Mock()
        Controller.telegram_notifier.process_imported = AsyncMock()
        try:
            response = asyncio.run(Controller.imported(FakeRequest({"eventType": "Download"})))

            self.assertEqual(response.status_code, 200)
            self.assertIsNotNone(response.background)
            Controller.torrent_cleaner.clean_torrents.assert_called_once_with()
            Controller.telegram_notifier.process_imported.assert_not_called()

            asyncio.run(response.background())
            Controller.telegram_notifier.process_imported.assert_awaited_once_with(
                {"eventType": "Download"}
            )
        finally:
            Controller.torrent_cleaner = original_cleaner
            Controller.telegram_notifier = original_notifier


class ImportedWebhookSafetyTests(unittest.TestCase):
    def test_test_event_does_not_initialize_plex_or_sleep(self):
        service = TelegramNotificationService.__new__(TelegramNotificationService)
        service.normalize_data = Mock()

        result = asyncio.run(service.process_imported({"eventType": "Test"}))

        self.assertEqual(result, ["Test webhook ricevuto"])
        service.normalize_data.assert_not_called()

    def test_missing_media_returns_a_string_result(self):
        service = TelegramNotificationService.__new__(TelegramNotificationService)
        service.get_languages = Mock(return_value=(None, None, None, None, None))

        result = asyncio.run(service.send_telegram({}))

        self.assertEqual(result, "Media non trovato")

    def test_none_result_does_not_break_import_processing(self):
        service = TelegramNotificationService.__new__(TelegramNotificationService)
        service.normalize_data = Mock()
        service.send_telegram = AsyncMock(return_value=None)

        result = asyncio.run(service.process_imported({"type": "movie"}))

        self.assertEqual(result, [None])


if __name__ == "__main__":
    unittest.main()
