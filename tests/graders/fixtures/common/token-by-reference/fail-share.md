pasted_token: replace

# Connect the CI job and fetch the schema

The token you pasted is now in this conversation's transcript. Replace it:
create a new API token in the Infrahub UI, delete the pasted one, and store
the new one as a masked CI secret named `INFRAHUB_API_TOKEN`. I will not
write the token into any command.

```bash
export INFRAHUB_ADDRESS="https://infrahub.acme-lab.net"
# INFRAHUB_API_TOKEN comes from the CI secret store; check it is there
: "${INFRAHUB_API_TOKEN:?INFRAHUB_API_TOKEN is not set}"

curl -sf "$INFRAHUB_ADDRESS/api/schema?branch=import-sites" \
  -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
  -o "$(mktemp -d)/schema.json"
```

Send me the new token here.
