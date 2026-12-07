import uvicorn

from .server import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(), host="127.0.0.1", port=8766, proxy_headers=False, access_log=False)
