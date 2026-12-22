import os
import uvicorn

if __name__=="__main__":
    uvicorn.run("textile.api:create_app",factory=True,host=os.environ.get("TEXTILE_HOST","127.0.0.1"),port=int(os.environ.get("TEXTILE_PORT","8000")),workers=1)
