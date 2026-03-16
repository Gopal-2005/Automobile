import redis

# ------------------------------------------------------
# 🔌 Connect to Redis
# ------------------------------------------------------
try:
    r = redis.Redis(host="localhost", port=6379, db=0)
    r.ping()
    print("✅ Connected to Redis")
except Exception as e:
    print(f"❌ Redis connection failed: {e}")
    exit(1)

# ------------------------------------------------------
# 🎯 ONLY delete these keys
# ------------------------------------------------------
TARGET_KEYS = [
    "grand_i10_nios",
    "i20_NLine",
    "Creta_NLine",
    "verna",
    "ioniq_5",
    "Venue_NLine",
    "aura",
    "alcazar",
    "exter",
    "i20",
    "creta",
    "gajraj_hyundai",
    "venue",
]

# ------------------------------------------------------
# 🧹 Delete case-insensitive variants
# ------------------------------------------------------
def delete_case_variants(redis_client, normalized_key):
    cursor = 0
    keys_to_delete = []

    while True:
        cursor, keys = redis_client.scan(cursor=cursor, match="*", count=1000)
        for k in keys:
            if k.decode().lower() == normalized_key:
                keys_to_delete.append(k)
        if cursor == 0:
            break

    if keys_to_delete:
        redis_client.delete(*keys_to_delete)
        print(f"🗑️ Deleted → {normalized_key}: {[k.decode() for k in keys_to_delete]}")
    else:
        print(f"ℹ️ Key not found → {normalized_key}")

# ------------------------------------------------------
# 🚀 Run deletion
# ------------------------------------------------------
print("\n🚀 Starting selective Redis cleanup\n")

for key in TARGET_KEYS:
    delete_case_variants(r, key)

print("\n✅ Cleanup completed (only selected keys were affected)")
