#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群相册列表 —— 走 web CGI，不是 OIDB。

GET https://h5.qzone.qq.com/proxy/domain/u.photo.qzone.qq.com/cgi-bin/upp/qun_list_album_v2
    ?random=7570&g_tk=<bkn>&format=json&cmd=qunGetAlbumList
     &qunId=<group_id>&start=0&num=1000&uin=<bot_uin>&getMemberRole=0
返回 { data: { album: [ {id, name, picNum, createTime, ...} ] } }
"""

import urllib.request, urllib.parse, json as _json
from 服务.账号 import 网页凭据


def 取列表(端, 参数):
    取 = 参数.get
    群 = int(取("group_id"))
    凭据 = 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 qzone p_skey")
    我 = str(凭据.get("uin") or getattr(端, "uin", 0) or 0)
    参 = urllib.parse.urlencode({
        "random": "7570",
        "g_tk": 凭据["bkn"],
        "format": "json",
        "inCharset": "utf-8",
        "outCharset": "utf-8",
        "qua": "V1_IPH_SQ_6.2.0_0_HDBM_T",
        "cmd": "qunGetAlbumList",
        "qunId": 群, "qunid": 群,
        "start": "0", "num": "1000",
        "uin": 我,
        "getMemberRole": "0",
    })
    url = f"https://h5.qzone.qq.com/proxy/domain/u.photo.qzone.qq.com/cgi-bin/upp/qun_list_album_v2?{参}"
    头 = 网页凭据.请求头(凭据)
    req = urllib.request.Request(url, headers=头)
    with urllib.request.urlopen(req, timeout=15) as r:
        j = _json.loads(r.read())
    return j.get("data") or {}
