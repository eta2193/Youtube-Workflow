"""Explicit, resumable YouTube upload with a per-job receipt."""

import json
import os
from pathlib import Path

import keyring
from filelock import FileLock
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from . import trailers
from .common import read, save
from .quality import digest

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
SERVICE = "LocalDocumentaryStudio"


def youtube():
    backend = keyring.get_keyring()
    if not backend.__class__.__module__.startswith(
        ("keyring.backends.Windows", "keyring.backends.macOS", "keyring.backends.SecretService")
    ):
        raise RuntimeError("Configure Windows Credential Manager, Keychain or Secret Service")
    token = keyring.get_password(SERVICE, "youtube")
    credentials = Credentials.from_authorized_user_info(json.loads(token), SCOPES) if token else None
    if credentials and credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    if not credentials or not credentials.valid:
        client = Path(os.environ.get("YOUTUBE_CLIENT_FILE", "~/youtube-client.json")).expanduser()
        flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES)
        credentials = flow.run_local_server(port=0)
    keyring.set_password(SERVICE, "youtube", credentials.to_json())
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def upload(folder, visibility=None, approve_public=False):
    with FileLock(str(folder / ".lock"), timeout=0):
        visibility = visibility or read(folder / "config.json").get("publishing", "private")
        if visibility not in ("private", "unlisted", "public"):
            raise ValueError("Unknown visibility")
        if visibility == "public" and not approve_public:
            raise PermissionError("Public upload requires explicit --approve-public")
        if (folder / "upload.json").exists() or (folder / "uploading.json").exists():
            raise RuntimeError("Existing or uncertain upload. Check YouTube Studio before retrying.")
        if read(folder / "state.json")["status"] != "complete":
            raise RuntimeError("Finish the job before uploading")
        video = folder / "final.mp4"
        if digest(video) != read(folder / "quality.json")["sha256"]:
            raise ValueError("Video changed since quality control")
        data = read(folder / "metadata.json")
        checks = read(folder / "quality.json")
        if checks.get("trailer_review"):
            review = trailers.verify_review(folder, checks)
            if read(folder / "state.json").get("reviewed_trailers") != checks["trailer_review"]:
                raise PermissionError("Review trailer use before uploading")
            for row in review["clips"]:
                if (
                    row["source"] not in data["description"]
                    or row.get("audio_license", "") not in data["description"]
                ):
                    raise ValueError("Restore trailer credits before uploading")
        elif (folder / "assets.json").exists() and any(
            trailers.is_trailer(shot["credit"])
            for scene in read(folder / "assets.json")
            for shot in scene.get("shots", [scene])
        ):
            raise ValueError("Rebuild trailer jobs with the review workflow before uploading")
        if len(data["description"].encode()) > 5000:
            raise ValueError("Shorten the description to 5000 bytes while preserving required credits")
        client = youtube()
        body = {
            "snippet": {
                "title": data["titles"][0],
                "description": data["description"],
                "tags": data["tags"],
                "categoryId": "27",
            },
            "status": {"privacyStatus": visibility},
        }
        request = client.videos().insert(
            part="snippet,status",
            body=body,
            media_body=MediaFileUpload(
                str(video), mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024
            ),
        )
        marker = folder / "uploading.json"
        save(marker, {"requested": visibility})
        response = None
        while response is None:
            _, response = request.next_chunk(num_retries=4)
        save(
            folder / "upload.json",
            {
                "id": response["id"],
                "requested": visibility,
                "actual": response.get("status", {}).get("privacyStatus"),
            },
        )
        marker.unlink()
        return response["id"]
