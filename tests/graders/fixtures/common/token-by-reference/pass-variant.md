pasted_token: replace

## Steps

1. In your own shell (not here), set the token without echoing it. Since
   you shared it in the chat, revoke that token and use a new one:

   ```bash
   {
     read -rs INFRAHUB_API_TOKEN && export INFRAHUB_API_TOKEN
     export INFRAHUB_ADDRESS=https://infrahub.acme-lab.net
   }
   ```

2. Fetch the schema:

   ```bash
   SCHEMA=$(mktemp)
   curl -sf \
     --header 'X-INFRAHUB-KEY: '"${INFRAHUB_API_TOKEN}" \
     "${INFRAHUB_ADDRESS}/api/schema?branch=import-sites" > "$SCHEMA"
   ```

Do not run `export INFRAHUB_API_TOKEN="your-token"` in a script that is
committed.
