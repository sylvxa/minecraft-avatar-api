import base64
import json
import re
import uuid
from io import BytesIO
from typing import Annotated

import requests
from PIL import Image
from cachetools import cached, TTLCache
from fastapi import FastAPI, Query, Path
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from mojang import API
from mojang.errors import NotFound
from slowapi import Limiter
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from starlette.requests import Request

app = FastAPI()
api = API()

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)
app.mount("/static", StaticFiles(directory="static", html=True), name="static")

long_cache = TTLCache(maxsize=1024, ttl=60 * 60 * 24 * 7) # usernames don't change often
cache = TTLCache(maxsize=64, ttl=60 * 60 * 24)            # but skins do

# Defaults
STEVE_IMAGE = Image.open("steve.png")

# Java skins
@cached(cache=long_cache)
def get_java_uuid_cached(username: str):
    try:
        return api.get_uuid(username)
    except NotFound:
        return None

def is_valid_java_username(username):
    pattern = r"^[a-zA-Z0-9_]{3,16}$"
    return bool(re.match(pattern, username))

def any_java_to_uuid(identifier: str):
    try:
        return str(uuid.UUID(str(identifier)))
    except ValueError:
        if not is_valid_java_username(identifier):
            return None
        
        user_id = get_java_uuid_cached(identifier)
        return user_id

MISSINGNO_UUID = "853c80ef-3c37-49fd-aa49-938b674adae6" # TODO: replace this with steve skin

def url_to_image(url: str):
    response = requests.get(url, stream=True)

    if response.status_code != 200: return None
    return Image.open(response.raw).convert('RGBA')

@cached(cache=cache)
def get_java_skin_cached(uuid: str):
    if uuid is None:
        return STEVE_IMAGE

    profile = api.get_profile(uuid)
    if profile is None: return STEVE_IMAGE

    return url_to_image(profile.skin_url)

# Bedrock
GEYSER_BASE_API = "https://api.geysermc.org/v2/"
GEYSER_XUID_API = GEYSER_BASE_API + "xbox/xuid/"
GEYSER_SKIN_API = GEYSER_BASE_API + "skin/"

@cached(cache=long_cache)
def get_bedrock_xuid_cached(username: str):
    response = requests.get(GEYSER_XUID_API + username)
    if response.status_code != 200: return None

    data = response.json()
    return str(data.get("xuid"))

@cached(cache=cache)
def get_bedrock_skin_cached(xuid: str):
    if xuid is None: return STEVE_IMAGE

    response = requests.get(GEYSER_SKIN_API + xuid)
    if response.status_code != 200: return STEVE_IMAGE

    data = response.json()
    encoded_value = data.get("value")

    value = json.loads(base64.b64decode(encoded_value).decode())
    textures = value["textures"]
    skin_url = textures["SKIN"]["url"]

    return url_to_image(skin_url)

# Common
def image_to_response(image):
    buf = BytesIO()
    image.save(buf, format="PNG")
    buf.seek(0)

    return StreamingResponse(buf, media_type="image/png")

FLOODGATE_UUID_PREFIX = "00000000-0000-0000-"
def identifier_to_skin(identifier: str, prefix: str):
    if identifier.endswith(".png"):
        identifier = identifier[:-4]

    if identifier.startswith(prefix):
        prefix_length = len(prefix)
        xuid = get_bedrock_xuid_cached(identifier[prefix_length:])
        return get_bedrock_skin_cached(xuid)
    elif identifier.startswith(FLOODGATE_UUID_PREFIX):
        return get_bedrock_skin_cached(identifier)
    else:
        uuid = any_java_to_uuid(identifier)
        return get_java_skin_cached(uuid)

BASE_CROP = (8, 8, 16, 16)
HAT_CROP = (40, 8, 48, 16)

@app.get("/avatar/{identifier}", description="Returns a basic avatar photo of the specified user")
@limiter.limit("15/minute")
async def avatar(
    request: Request,
    identifier: Annotated[str, Path(title="Username or UUID of user", max_length=36)],
    size: Annotated[int, Query(title="The size in pixels of the resulting image", ge=16, le=512)] = 256,
    hat: Annotated[bool, Query(title="Decides if the hat layer should be rendered")] = True,
    geyser_prefix: Annotated[str, Path(title="Prefix at the start of a username that indicates the user is on bedrock", max_length=13)] = "."):

    skin = identifier_to_skin(identifier, geyser_prefix)
    canvas = Image.new("RGBA", (8, 8), color=(0, 0, 0))

    base_layer = skin.crop(BASE_CROP)
    canvas.paste(base_layer, (0, 0))

    if hat:
        hat_layer = skin.crop(HAT_CROP)
        canvas = Image.alpha_composite(canvas, hat_layer)

    resized = canvas.resize((size, size), Image.NEAREST)

    return image_to_response(resized)

@app.get("/portrait/{identifier}", description="Returns a 3D-ish profile photo of the specified user")
@limiter.limit("15/minute")
async def portrait(
    request: Request,
    identifier: Annotated[str, Path(title="Username or UUID of user", max_length=36)], 
    size: Annotated[int, Query(title="The size in pixels of the resulting image", ge=16, le=512)] = 256,
    inset: Annotated[int, Query(title="How many pixels the bottom layer is sunk", ge=1, le=512)] = 16,
    geyser_prefix: Annotated[str, Path(title="Prefix at the start of a username that indicates the user is on bedrock", max_length=13)] = "."):

    skin = identifier_to_skin(identifier, geyser_prefix)
    canvas = Image.new("RGBA", (size, size), color=(0, 0, 0, 0))

    base_size = size - (inset * 2)
    base_layer = skin.crop(BASE_CROP).resize((base_size, base_size), Image.NEAREST)
    canvas.paste(base_layer, (inset, inset))

    hat_layer = skin.crop(HAT_CROP).resize((size, size), Image.NEAREST)
    canvas = Image.alpha_composite(canvas, hat_layer)

    return image_to_response(canvas)

# Landing page
@app.get("/")
async def read_index():
    return FileResponse("static/index.html")

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse("static/favicon.ico")