from dataclasses import asdict, dataclass
import hashlib
import json
from math import sqrt
import re
import struct
from time import monotonic

from redis.asyncio import Redis
from redis.exceptions import ResponseError

DIM = 64
VERSION = "runbook-v1"
VOCAB = {
    "staging": {"staging", "preproduction", "preprod"},
    "access": {"access", "permissions", "permission", "credentials"},
    "kubernetes": {"kubernetes", "k8s", "cluster"},
    "password": {"password", "passphrase"},
    "reset": {"reset", "change", "recover"},
    "incident": {"incident", "outage"},
    "status": {"status", "health", "metrics"},
}
STOP = {"a", "an", "the", "to", "i", "my", "do", "for", "of", "what", "is", "how", "get",
        "can", "request", "procedure", "steps", "environment", "please", "need", "team"}
DYNAMIC = re.compile(r"\b(current|currently|live|today|now|my account|password is|tomorrow|tonight|latest|yesterday)\b|@|\d{4,}", re.I)


def concepts(query):
    return {name for name, variants in VOCAB.items() if variants.intersection(re.findall(r"[a-z0-9]+", query.lower()))}


def intent(query: str) -> str | None:
    words = concepts(query)
    if {"staging", "access", "kubernetes"} <= words and words <= {"staging", "access", "kubernetes"}:
        return "staging_access"
    if {"password", "reset"} <= words and words <= {"password", "reset"}:
        return "password_reset"
    return None


def eligible(query, force, private=False):
    tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
    permitted = STOP.union(*VOCAB.values(), {"where", "submit", "user", "login", "ask", "obtain", "process"})
    return (not (force or private or DYNAMIC.search(query))
            and intent(query) is not None and tokens <= permitted)


def embed(text):
    """Local, deterministic concept and hashed lexical features for the sample runbook domain."""
    tokens = set(re.findall(r"[a-z0-9]+", text.lower()))
    vector = [0.0] * DIM
    for i, variants in enumerate(VOCAB.values()):
        if tokens & variants:
            vector[i] = 1.0
            tokens -= variants
    for word in tokens - STOP:
        position = len(VOCAB) + int.from_bytes(hashlib.blake2s(word.encode(), digest_size=4).digest(), "big") % (DIM-len(VOCAB))
        vector[position] += .15
    norm = sqrt(sum(value * value for value in vector)) or 1
    return [value/norm for value in vector]


def cosine(a,b):
    return max(-1.0,min(1.0,sum(x*y for x,y in zip(a,b))))


def scope_id(tenant, model_scope, topic):
    return hashlib.sha256(f"{tenant}|{model_scope}|{VERSION}|{topic}".encode()).hexdigest()


@dataclass(frozen=True)
class Answer:
    text: str
    prompt_tokens: int
    completion_tokens: int
    usd: float
    generation_ms: float


class MemoryCache:
    def __init__(self):
        self.entries = {}

    async def health(self):
        return True

    async def get(self, scope, vector, threshold):
        now = monotonic()
        best = (None, -1.0)
        for key, (sid, candidate, answer, expires) in list(self.entries.items()):
            if expires <= now:
                self.entries.pop(key, None)
            elif sid == scope:
                score = cosine(vector,candidate)
                if score > best[1]:
                    best = (answer,score)
        return (best[0] if best[1] >= threshold else None, best[1])

    async def set(self,scope,vector,answer,ttl):
        self.entries[(scope,tuple(vector))]=(scope,vector,answer,monotonic()+ttl)


class RedisCache:
    INDEX = "ad331:semantic:v1"
    PREFIX = "ad331:cache:v1:"

    def __init__(self, url):
        self.client = Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2, protocol=2)

    async def initialize(self):
        try:
            await self.client.execute_command(
                "FT.CREATE", self.INDEX, "ON", "HASH", "PREFIX", 1, self.PREFIX,
                "SCHEMA", "scope", "TAG", "vector", "VECTOR", "HNSW", 10,
                "TYPE", "FLOAT32", "DIM", DIM, "DISTANCE_METRIC", "COSINE", "M", 16, "EF_CONSTRUCTION", 100,
            )
        except ResponseError as exc:
            if "index already exists" not in str(exc).lower():
                raise

    async def health(self):
        return bool(await self.client.ping())

    @staticmethod
    def packed(vector):
        return struct.pack(f"<{DIM}f",*vector)

    async def get(self,scope,vector,threshold):
        raw = await self.client.execute_command(
            "FT.SEARCH",self.INDEX,"(@scope:{"+scope+"})=>[KNN 1 @vector $vec AS distance]",
            "PARAMS",2,"vec",self.packed(vector),"RETURN",2,"distance","answer","SORTBY","distance","DIALECT",2)
        if raw[0] == 0:
            return None,-1.0
        fields = dict(zip(raw[2][::2], raw[2][1::2]))
        similarity = max(-1.0,min(1.0,1-float(fields[b"distance"])))
        return (Answer(**json.loads(fields[b"answer"])) if similarity >= threshold else None,similarity)

    async def set(self,scope,vector,answer,ttl):
        raw=self.packed(vector)
        key=self.PREFIX+scope+":"+hashlib.sha256(raw).hexdigest()
        async with self.client.pipeline(transaction=True) as pipe:
            pipe.hset(key,mapping={"scope":scope,"vector":raw,"answer":json.dumps(asdict(answer))})
            pipe.expire(key,ttl)
            await pipe.execute()
