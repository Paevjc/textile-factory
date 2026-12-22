import os
import uvicorn

if __name__=="__main__":
    # Pairing requires a direct loopback connection. Ignore forwarded client addresses.
    uvicorn.run("textile.api:create_app",factory=True,host=os.environ.get("TEXTILE_HOST","127.0.0.1"),
                port=int(os.environ.get("TEXTILE_PORT","8000")),workers=1,proxy_headers=False,access_log=False)
