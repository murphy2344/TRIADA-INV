"""Strict Redis transport for durable failover records.

Unlike the dedup cache, transport failures must never look like missing data.
This module is a building block; it does not switch the SQL backend.
"""
import asyncio
import json
import os
import uuid


class BackupUnavailable(RuntimeError):
    pass


class BackupLimit(BackupUnavailable):
    """Provider rejected a request on a quota or capacity limit."""


class RedisBackup:
    def __init__(self, command):
        self.command = command

    async def append(self, operation, payload, operation_id=None):
        """Persist an immutable operation; retries reuse the same operation ID."""
        operation_id = operation_id or uuid.uuid4().hex
        if not isinstance(operation_id, str) or not operation_id.isalnum():
            raise ValueError("Invalid operation ID")
        record = json.dumps({"operation": operation, "payload": payload},
                            sort_keys=True, separators=(",", ":"), allow_nan=False)
        key = "triada:failover:v1:op:" + operation_id
        # Atomic insertion and indexing. No TTL: unacknowledged writes must survive.
        script = """
local old = redis.call('GET', KEYS[1])
if old then
  if old ~= ARGV[1] then return -1 end
  return 0
end
redis.call('SET', KEYS[1], ARGV[1])
redis.call('RPUSH', KEYS[2], ARGV[2])
return 1
"""
        result = await self.command(["EVAL", script, 2, key,
                                     "triada:failover:v1:pending", record, operation_id])
        if result not in (0, 1):
            raise BackupUnavailable("Backup operation rejected")
        return operation_id


async def redis_command(command):
    import aiohttp
    url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().strip('"').rstrip("/")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip().strip('"')
    if not url.startswith("https://") or not token:
        raise BackupUnavailable("Backup configuration unavailable")
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
            async with session.post(url, json=command,
                                    headers={"Authorization": "Bearer " + token}) as response:
                if response.status in (402, 413, 429, 507):
                    raise BackupLimit(f"Upstash limit (HTTP {response.status})")
                if response.status != 200:
                    raise BackupUnavailable("Backup HTTP status " + str(response.status))
                data = await response.json()
                error = str(data.get("error", "")).lower() if isinstance(data, dict) else ""
                if any(word in error for word in ("quota", "limit", "oom", "maxmemory")):
                    raise BackupLimit("Upstash capacity limit")
                if not isinstance(data, dict) or data.get("error") or "result" not in data:
                    raise BackupUnavailable("Backup command failed")
                return data["result"]
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        raise BackupUnavailable("Backup transport failed") from None
