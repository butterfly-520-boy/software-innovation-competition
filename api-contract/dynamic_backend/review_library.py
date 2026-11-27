"""Supplemental public video references indexed by verified model identity."""
from .identification import identify


# This editorial list supplements automatic public test discovery. The live source
# must still return the same video ID and an exact model before it can be attached.
PUBLIC_VIDEOS = {
    "apple:iphone17pro": ("BV16kJkzpE3k",),
}


def supplemental_reviews(collect, identity, force=False):
    for video_id in PUBLIC_VIDEOS.get(identity.model_key, ()):
        url = f"https://www.bilibili.com/video/{video_id}/"
        source = collect(url, force=force)
        video = source.video_metadata or {}
        if video.get("bvid") != video_id or source.status != "metadata_only":
            continue
        matched = identify(source.title, source.brand, source.category, source.model_hint, source.source_kind)
        if matched.status == "identified" and matched.model_key == identity.model_key:
            source.identity = matched
            yield source
