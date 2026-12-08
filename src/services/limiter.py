from redis.asyncio import Redis
from pyrate_limiter import Limiter, Rate, RedisStateStore, StateBucket, Duration
from src.conf.config import settings

redis = Redis.from_url(f"redis://{settings.redis_host}:{settings.redis_port}")
store = RedisStateStore(redis, "read_note_limit")          
bucket = StateBucket([Rate(10, Duration.MINUTE)], store=store)
limiter = Limiter(bucket)