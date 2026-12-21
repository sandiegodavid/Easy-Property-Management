"""Bounded, peer-authenticated private provisioning RPC. One request per connection."""

import logging
from pathlib import Path
import socket
from typing import Literal

from app.modules.host_agent.infrastructure.unix_transport import peer_uid
from app.modules.hosted_admin.infrastructure.automation import Effect, Receipt
from app.modules.hosted_admin.infrastructure.provision_worker import (
    Disagreement,
    Retryable,
    Uncertain,
)
from app.platform.hosted_contracts.values import Contract

LIMIT = 4096
CLIENT_TIMEOUT_SECONDS = 300
LOG = logging.getLogger(__name__)


class Command(Contract):
    verb: Literal["apply", "inspect"]
    effect: Effect


class Reply(Contract):
    status: Literal["verified", "absent", "unknown", "disagreement", "retryable"]
    receipt: Receipt | None = None


def receive(sock, uid, model):
    if peer_uid(sock) != uid:
        raise Disagreement()
    with sock.makefile("rb") as stream:
        data = stream.readline(LIMIT + 1)
    if len(data) > LIMIT or not data.endswith(b"\n"):
        raise Uncertain()
    return model.model_validate_json(data)


def handle(sock, uid, authority):
    sock.settimeout(5)
    try:
        command = receive(sock, uid, Command)
        receipt = authority.execute(command)
        if receipt is None and command.verb == "inspect":
            reply = Reply(status="absent")
        elif receipt and receipt.matches(command.effect):
            reply = Reply(status="verified", receipt=receipt)
        else:
            raise Uncertain()
    except Disagreement:
        reply = Reply(status="disagreement")
    except Retryable:
        reply = Reply(status="retryable")
    except Exception as exc:
        LOG.warning("Provisioning channel dispatch failed (%s)", type(exc).__name__)
        reply = Reply(status="unknown")
    try:
        sock.sendall(reply.model_dump_json().encode() + b"\n")
    except OSError as exc:
        LOG.warning("Provisioning channel reply failed (%s)", type(exc).__name__)


class Channel:
    def __init__(self, deployment, path: Path, uid: int, *, timeout: int = CLIENT_TIMEOUT_SECONDS):
        self.deployment = deployment
        self.path = path
        self.uid = uid
        self.timeout = timeout

    def inspect(self, effect):
        return self._send(Command(verb="inspect", effect=effect))

    def apply(self, effect):
        return self._send(Command(verb="apply", effect=effect))

    def _send(self, command):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(self.timeout)
            sock.connect(str(self.path))
            if peer_uid(sock) != self.uid:
                raise Disagreement()
            sock.sendall(command.model_dump_json().encode() + b"\n")
            reply = receive(sock, self.uid, Reply)
        if reply.status == "absent" and command.verb == "inspect" and not reply.receipt:
            return None
        if reply.status == "verified" and reply.receipt:
            return reply.receipt
        if reply.status == "disagreement":
            raise Disagreement()
        if reply.status == "retryable" and command.verb == "apply":
            raise Retryable()
        raise Uncertain()
