import os
import json
import redis

# ------------------------------------------------------
# 🔧 Normalize keys for Redis (lowercase + safe characters)
# ------------------------------------------------------
def normalize_key(name: str) -> str:
    return (
        name.replace("×", "x")          # Unicode multiply → x
            .replace("\u2011", "-")     # Unicode hyphen → -
            .replace(" ", "_")          # Space → underscore
            .lower()
    )

# ------------------------------------------------------
# 🔌 Connect to Redis
# ------------------------------------------------------
try:
    r = redis.Redis(host='localhost', port=6379, db=0)
    r.ping()
    print("✅ Connected to Redis successfully")
except Exception as e:
    print(f"❌ Redis connection failed: {e}")
    exit()

# ------------------------------------------------------
# 📁 Discover folders in current directory
# ------------------------------------------------------
base_folder_path = "."
subfolders = [
    f for f in os.listdir(base_folder_path)
    if os.path.isdir(os.path.join(base_folder_path, f))
]

print(f"\n📁 Found {len(subfolders)} folders: {subfolders}\n")

total_updated = 0
total_failed = 0

# ------------------------------------------------------
# 🔄 Recursive dictionary merge
# ------------------------------------------------------
def merge_dicts(old: dict, new: dict):
    for k, v in new.items():
        if k in old and isinstance(old[k], dict) and isinstance(v, dict):
            merge_dicts(old[k], v)
        else:
            old[k] = v

# ------------------------------------------------------
# 🔁 Process each folder
# ------------------------------------------------------
for folder_name in subfolders:
    print(f"\n🔄 Processing folder: {folder_name}")

    folder_updated = 0
    folder_failed = 0
    folder_path = os.path.join(base_folder_path, folder_name)

    try:
        for filename in os.listdir(folder_path):

            if not filename.endswith(".json"):
                continue

            print(f"  🔍 Found file: {filename}")
            file_path = os.path.join(folder_path, filename)

            # -----------------------------
            # Read JSON file
            # -----------------------------
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    json_data = json.load(f)
            except Exception as e:
                print(f"  ❌ Failed to read {filename}: {e}")
                folder_failed += 1
                total_failed += 1
                continue

            # -----------------------------
            # Construct Redis key
            # -----------------------------
            key_base = filename.replace(".json", "")
            key = normalize_key(key_base)
            
            # 🔄 Map kia_main to gajraj_kia
            if key == "kia_main":
                key = "gajraj_kia"

            # -----------------------------
            # 🚨 SPECIAL CASE: Gajraj Kia
            # Always overwrite
            # -----------------------------
            kia_keys = ["gajraj_kia", "Gajraj_kia", "gajraj_kia_main_menu"]

            if key in kia_keys:
                try:
                    print(f"  ⚠️ Force-overwriting Kia menu → key: {key}")
                    r.set(key, json.dumps(json_data))
                    folder_updated += 1
                    total_updated += 1
                except Exception as e:
                    print(f"  ❌ Failed Kia overwrite '{key}': {e}")
                    folder_failed += 1
                    total_failed += 1
                continue

            # -----------------------------
            # Normal merge and update
            # -----------------------------
            try:
                existing_raw = r.get(key)

                if existing_raw:
                    try:
                        existing_json = json.loads(existing_raw)
                        merge_dicts(existing_json, json_data)
                        final_json = existing_json
                    except Exception as e:
                        print(f"  ⚠️ Could not parse existing data for '{key}', overwriting: {e}")
                        final_json = json_data
                else:
                    final_json = json_data

                # Save merged/overwritten JSON
                r.set(key, json.dumps(final_json))
                print(f"  ✅ Updated: {key}")

                folder_updated += 1
                total_updated += 1

            except Exception as e:
                print(f"  ❌ Failed to update '{key}': {e}")
                folder_failed += 1
                total_failed += 1

    except Exception as e:
        print(f"❌ Folder processing error [{folder_name}]: {e}")
        continue

    print(f"  📊 Folder summary: {folder_updated} updated, {folder_failed} failed")

# ------------------------------------------------------
# 🧾 FINAL SUMMARY
# ------------------------------------------------------
print("\n📊 FINAL SUMMARY")
print(f"   📁 Folders processed: {len(subfolders)}")
print(f"   ✅ Total updated: {total_updated}")
print(f"   ❌ Total failed: {total_failed}")
