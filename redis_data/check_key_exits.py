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
# 🎯 Keys to check (from your list)
# ------------------------------------------------------
CHECK_KEYS = [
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
# 🔍 Check case-insensitive existence
# ------------------------------------------------------
def check_case_insensitive(redis_client, normalized_key):
    cursor = 0
    found_keys = []

    while True:
        cursor, keys = redis_client.scan(cursor=cursor, match="*", count=1000)
        for k in keys:
            if k.decode().lower() == normalized_key:
                found_keys.append(k.decode())
        if cursor == 0:
            break

    return found_keys

# ------------------------------------------------------
# 🚀 Run check
# ------------------------------------------------------
print("\n🔎 Checking Redis keys\n")

for key in CHECK_KEYS:
    matches = check_case_insensitive(r, key)

    if matches:
        print(f"✅ EXISTS → {key} : {matches}")
    else:
        print(f"❌ NOT FOUND → {key}")

print("\n🏁 Check completed")
