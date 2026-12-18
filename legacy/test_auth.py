import requests
import json
import os

supabase_url = os.environ["SUPABASE_URL"]
# Credential removed in M1 (was a hard-coded Supabase service_role JWT). Rotate it; see docs/milestones/M1.md.
anon_key = os.environ["SUPABASE_ANON_KEY"]

print("We don't have a user password, so we can't easily sign in via REST unless we create a test user.")

