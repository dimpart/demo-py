from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from dimsdk import EntityType
from dimples.conn import MessageWrapper
from dimples.conn.ws import WSArrival, WSPorter
from dimples.server.session import ServerSession, _load_cached_messages


class OfflineAckTests(IsolatedAsyncioTestCase):

    async def test_redelivery_until_matching_ack(self):
        receiver = SimpleNamespace(type=EntityType.USER)
        msg = Mock(sender='sender', receiver=receiver, group=None, type=1, time=1)
        msg.get = {'signature': 'test-signature'}.get
        payload = b'{"signature":"test-signature"}'
        db = AsyncMock()
        pending = [msg]
        db.get_reliable_messages.return_value = pending

        async def remove(msg, receiver):
            pending.remove(msg)
            return True

        db.remove_reliable_message.side_effect = remove
        messenger = AsyncMock(database=db)
        messenger.serialize_message.return_value = payload
        session = Mock(identifier=receiver, messenger=messenger)
        session.porter_sent = ServerSession.porter_sent.__get__(session)

        async def reconnect(expected):
            porter = WSPorter(remote=('127.0.0.1', 9394), local=None)
            porter.delegate = session
            conn = AsyncMock(vacant=True)
            conn.send_data.side_effect = lambda data: len(data)
            await porter.set_connection(conn)
            # The client opts in to ACKs during the handshake.
            await porter._check_arrival(WSArrival(package=b'', payload=b'ACK:{"signature":"hello"}'))

            async def queue(msg, data, priority):
                ship = porter.pack(payload=data, priority=priority, needs_respond=True)
                return await porter.send_ship(MessageWrapper(msg=msg, ship=ship))

            session.queue_message_package = queue
            await _load_cached_messages(identifier=receiver, session=session)
            await porter.process()
            self.assertEqual(conn.send_data.await_count, expected)
            return porter

        # Disconnect without acknowledging the first transmission.
        await reconnect(expected=1)
        db.remove_reliable_message.assert_not_awaited()
        porter = await reconnect(expected=1)
        await porter._check_arrival(WSArrival(package=b'', payload=b'ACK:{"signature":"other"}'))
        db.remove_reliable_message.assert_not_awaited()
        for _ in range(2):
            await porter._check_arrival(WSArrival(package=b'', payload=b'ACK:' + payload))
        db.remove_reliable_message.assert_awaited_once_with(msg=msg, receiver=receiver)
        await reconnect(expected=0)
