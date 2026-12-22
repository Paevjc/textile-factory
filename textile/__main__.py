import os
import uvicorn

if __name__=="__main__":
    # Pairing requires a direct loopback connection. Ignore forwarded client addresses.
    host="0.0.0.0" if os.getenv("TEXTILE_CAMERA_LAN")=="1" else os.getenv("TEXTILE_HOST","127.0.0.1")
    uvicorn.run("textile.api:create_app",factory=True,host=host,
                port=int(os.environ.get("TEXTILE_PORT","8000")),workers=1,proxy_headers=False,access_log=False)
