from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from dimsdk import EntityType
from dimples.server.dispatcher import Dispatcher


class DispatcherTests(IsolatedAsyncioTestCase):

    def setUp(self):
        # Avoid replacing the dependencies of the shared singleton.
        self.dispatcher = type(Dispatcher())()
        self.dispatcher.mdb = AsyncMock()
        self.dispatcher.deliver = AsyncMock()
        self.push = self.enter_patch(patch('dimples.server.dispatcher.PushCenter'))
        self.receipt = self.enter_patch(patch('dimples.server.dispatcher.ReceiptCommand.create'))
        self.receiver = SimpleNamespace(type=EntityType.USER, is_group=False, is_broadcast=False)
        self.msg = SimpleNamespace(sender=self.receiver, receiver=self.receiver, group=None, envelope=object())

    def enter_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    async def dispatch(self, saved, responses=None):
        self.dispatcher.mdb.cache_reliable_message.return_value = saved
        self.dispatcher.deliver.push_message.return_value = responses
        return await self.dispatcher.deliver_message(msg=self.msg, receiver=self.receiver)

    async def test_offline_user_saved(self):
        await self.dispatch(True)
        self.receipt.assert_called_once_with(text='Message cached.', envelope=self.msg.envelope)
        self.push.return_value.push_notification.assert_called_once_with(msg=self.msg)

    async def test_offline_user_cache_disabled(self):
        await self.dispatch(None)
        self.receipt.assert_called_once_with(text='Message not cached.', envelope=self.msg.envelope)

    async def test_offline_bot_cache_failed(self):
        self.receiver.type = EntityType.BOT
        await self.dispatch(False)
        self.receipt.assert_called_once_with(text='Message not cached.', envelope=self.msg.envelope)
        self.push.assert_not_called()

    async def test_station_redirect_without_storage(self):
        self.receiver.type = EntityType.STATION
        self.dispatcher.deliver.redirect_message.return_value = None
        await self.dispatch(True)
        self.dispatcher.mdb.cache_reliable_message.assert_not_awaited()
        self.receipt.assert_called_once_with(text='Message not cached.', envelope=self.msg.envelope)

    async def test_online_delivery_without_storage(self):
        delivered = [object()]
        self.assertIs(await self.dispatch(False, delivered), delivered)
        self.receipt.assert_not_called()

    async def test_missing_bridge(self):
        await self.dispatch(False, [])
        self.receipt.assert_called_once_with(text='Message received.', envelope=self.msg.envelope)
