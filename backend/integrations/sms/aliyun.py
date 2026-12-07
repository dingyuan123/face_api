"""阿里云短信 SendSms 发送适配器，不记录 AccessKey、手机号或验证码。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from xml.etree import ElementTree

from django.conf import settings

from backend.common.crypto import sensitive_fingerprint
from backend.integrations.sms.contracts import (
    SmsProviderError,
    SmsProviderUnavailable,
    SmsSendResult,
)

logger = logging.getLogger("jianmianliao.sms.aliyun")


def _endpoint_host(value: str) -> str:
    """把 SDK Endpoint 规范为纯主机名，避免把 https:// 写入 HTTP Host 头。"""
    raw = str(value or "").strip()
    if "://" in raw:
        raw = urlsplit(raw).netloc
    else:
        raw = raw.split("/", 1)[0]
    return raw.rstrip("/")


def _mapping_value(mapping: Any, names: tuple[str, ...]) -> str:
    """从异常详情字典中安全读取请求标识或错误码，不读取敏感正文。"""
    if not isinstance(mapping, dict):
        return ""
    normalized = {str(key).lower(): value for key, value in mapping.items()}
    for name in names:
        value = normalized.get(name.lower())
        if value not in (None, ""):
            return str(value)
    return ""


def _response_request_id(response: Any) -> str:
    """从阿里云 HTTP 响应头读取 RequestId，兼容不同 SDK 响应对象。"""
    headers = getattr(response, "headers", None)
    if not isinstance(headers, dict):
        return ""
    normalized = {str(key).lower(): value for key, value in headers.items()}
    for name in ("x-acs-request-id", "x-ca-request-id", "request-id", "requestid"):
        value = normalized.get(name)
        if value not in (None, ""):
            return str(value)
    return ""


def _provider_payload_from_exception(exc: Exception) -> tuple[str, dict[str, Any]]:
    """从 SDK 的响应解析异常中恢复脱敏后的 JSON/XML 业务响应。"""
    candidates = [
        exc,
        getattr(exc, "inner_exception", None),
        getattr(exc, "exception", None),
        getattr(exc, "__cause__", None),
        getattr(exc, "__context__", None),
    ]
    prefix = 'Failed to parse the value as json format, Value: "'
    for candidate in candidates:
        message = str(candidate or "")
        if not message.startswith(prefix) or not message.endswith('".'):
            continue
        body = message[len(prefix) : -2]
        stripped = body.strip()
        if not stripped:
            return "EMPTY", {}
        try:
            payload = json.loads(stripped)
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            return "JSON", payload
        if stripped.startswith("<"):
            try:
                root = ElementTree.fromstring(stripped)
            except ElementTree.ParseError:
                return "HTML" if "<html" in stripped.lower() else "XML", {}
            payload = {
                child.tag: (child.text or "").strip()
                for child in list(root)
                if (child.text or "").strip()
            }
            return "XML", payload
        return "HTML" if "<html" in stripped.lower() else "TEXT", {}
    return "", {}


def _exception_location(exc: Any) -> str:
    """返回异常最终抛出位置，只记录文件名和行号，不记录异常正文。"""
    traceback = getattr(exc, "__traceback__", None)
    last_frame = None
    while traceback is not None:
        last_frame = traceback
        traceback = traceback.tb_next
    if last_frame is None:
        return ""
    filename = Path(last_frame.tb_frame.f_code.co_filename).name
    return f"{filename}:{last_frame.tb_lineno}"


def _exception_category(error_type: str, message: str) -> str:
    """把第三方异常归类为可检索的诊断标签，不输出原始异常内容。"""
    if "Failed to parse the value as json format" in message:
        return "NON_JSON_PROVIDER_RESPONSE"
    if "RegionId is empty" in message:
        return "REGION_ID_MISSING"
    if "Missing root tag" in message:
        return "INVALID_XML_PROVIDER_RESPONSE"
    if "buffer is empty" in message:
        return "EMPTY_HTTP_RESPONSE"
    if error_type in {"ClientException", "ServerException", "ThrottlingException"}:
        return "ALIYUN_API_EXCEPTION"
    return "UNKNOWN_PROVIDER_ERROR"


def _exception_context(exc: Exception) -> dict[str, Any]:
    """提取阿里云 SDK 异常的安全诊断信息，避免把手机号、验证码或密钥写入日志。"""
    request_id = ""
    provider_code = ""
    status_code: int | str = ""
    inner_error_type = ""
    inner_error_message = ""
    inner_error_location = ""

    candidates = [
        exc,
        getattr(exc, "inner_exception", None),
        getattr(exc, "exception", None),
        getattr(exc, "__cause__", None),
        getattr(exc, "__context__", None),
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        if candidate is not exc and inner_error_type == "":
            inner_error_type = type(candidate).__name__
            inner_error_message = str(candidate)
            inner_error_location = _exception_location(candidate)
        request_id = request_id or str(getattr(candidate, "request_id", "") or "")
        provider_code = provider_code or str(getattr(candidate, "code", "") or "")
        status_code = status_code or getattr(candidate, "status_code", "")
        status_code = status_code or getattr(candidate, "statusCode", "")
        data = getattr(candidate, "data", None)
        request_id = request_id or _mapping_value(
            data,
            ("RequestId", "requestId", "request_id"),
        )
        provider_code = provider_code or _mapping_value(data, ("Code", "code"))
        status_code = status_code or _mapping_value(data, ("statusCode", "status_code"))
        response = getattr(candidate, "http_response", None) or getattr(candidate, "response", None)
        request_id = request_id or _response_request_id(response)

    sdk_request = getattr(exc, "last_request", None)
    sdk_query = getattr(sdk_request, "query", None)
    sdk_headers = getattr(sdk_request, "headers", None)
    request_host = str(getattr(sdk_request, "host", "") or "")
    if not request_host and isinstance(sdk_headers, dict):
        request_host = str(sdk_headers.get("host", "") or "")
    request_host = _endpoint_host(request_host)
    response_kind, provider_payload = _provider_payload_from_exception(exc)
    request_id = request_id or _mapping_value(
        provider_payload,
        ("RequestId", "requestId", "request_id"),
    )
    provider_code = provider_code or _mapping_value(provider_payload, ("Code", "code"))

    return {
        "error_type": type(exc).__name__,
        "inner_error_type": inner_error_type,
        "inner_error_category": _exception_category(inner_error_type, inner_error_message),
        "inner_error_location": inner_error_location,
        "provider_request_host": request_host,
        "provider_request_action": _mapping_value(sdk_query, ("Action", "action")),
        "provider_request_version": _mapping_value(sdk_query, ("Version", "version")),
        "provider_request_format": _mapping_value(sdk_query, ("Format", "format")),
        "provider_response_kind": response_kind,
        "provider_response_length": len(str(inner_error_message)),
        "provider_response_fingerprint": sensitive_fingerprint({"response": inner_error_message})[
            :16
        ],
        "provider_request_id": request_id,
        "provider_code": provider_code,
        "provider_status_code": status_code,
        "error_message_fingerprint": sensitive_fingerprint({"message": str(exc)})[:16],
    }


class AliyunSmsGateway:
    """使用阿里云短信服务发送验证码短信。"""

    def __init__(self) -> None:
        self._validate_config()
        try:
            from alibabacloud_dysmsapi20170525 import models as sms_models
            from alibabacloud_dysmsapi20170525.client import Client
            from alibabacloud_tea_openapi import models as open_api_models
        except ImportError as exc:
            raise SmsProviderUnavailable(
                "阿里云短信 SDK 未安装",
                provider_status="SDK_NOT_INSTALLED",
            ) from exc
        config = open_api_models.Config(
            access_key_id=settings.ALIYUN_SMS_ACCESS_KEY_ID,
            access_key_secret=settings.ALIYUN_SMS_ACCESS_KEY_SECRET,
            region_id=settings.ALIYUN_SMS_REGION_ID,
            endpoint=_endpoint_host(settings.ALIYUN_SMS_ENDPOINT),
            # Dysmsapi 使用传统 RPC 风格并要求 Format=json; 显式指定 v2 避免 SDK
            # 走通用 OpenAPI 路径后把阿里云 XML/非 JSON 错误响应当作 JSON 解析。
            signature_algorithm="v2",
        )
        self.client = Client(config)
        self.models = sms_models

    def _validate_config(self) -> None:
        required = {
            "ALIYUN_SMS_ACCESS_KEY_ID": settings.ALIYUN_SMS_ACCESS_KEY_ID,
            "ALIYUN_SMS_ACCESS_KEY_SECRET": settings.ALIYUN_SMS_ACCESS_KEY_SECRET,
            "ALIYUN_SMS_SIGN_NAME": settings.ALIYUN_SMS_SIGN_NAME,
            "ALIYUN_SMS_TEMPLATE_CODE": settings.ALIYUN_SMS_TEMPLATE_CODE,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise SmsProviderUnavailable(
                "阿里云短信配置不完整",
                provider_status="CONFIG_INCOMPLETE",
                missing_config=missing,
            )

    def send_sms(self, *, phone: str, code: str) -> SmsSendResult:
        """调用阿里云 SendSms 发送验证码并返回脱敏结果。"""
        request = self.models.SendSmsRequest(
            phone_numbers=phone,
            sign_name=settings.ALIYUN_SMS_SIGN_NAME,
            template_code=settings.ALIYUN_SMS_TEMPLATE_CODE,
            template_param=json.dumps(
                {settings.ALIYUN_SMS_TEMPLATE_PARAM_KEY: code},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        )
        try:
            response = self.client.send_sms(request)
        except Exception as exc:
            context = _exception_context(exc)
            response_kind, provider_payload = _provider_payload_from_exception(exc)
            provider_code = _mapping_value(provider_payload, ("Code", "code"))
            provider_request_id = _mapping_value(
                provider_payload,
                ("RequestId", "requestId", "request_id"),
            )
            biz_id = _mapping_value(provider_payload, ("BizId", "bizId", "biz_id"))
            if provider_code.upper() == "OK":
                logger.info(
                    "阿里云短信发送成功",
                    extra={
                        "event": "sms.aliyun.send_succeeded_after_response_recovery",
                        "sms_provider": "ALIYUN",
                        "provider_code": provider_code,
                        "provider_request_id": provider_request_id,
                        "provider_message_id": biz_id,
                        "provider_response_kind": response_kind,
                    },
                )
                return SmsSendResult(
                    provider_request_id=provider_request_id,
                    provider_message_id=biz_id,
                    status="SENT",
                )
            logger.warning(
                "阿里云短信请求失败",
                extra={
                    "event": "sms.aliyun.request_failed",
                    "sms_provider": "ALIYUN",
                    "provider_endpoint": settings.ALIYUN_SMS_ENDPOINT,
                    "provider_region": settings.ALIYUN_SMS_REGION_ID,
                    **context,
                },
            )
            if provider_payload:
                raise SmsProviderError(
                    "阿里云短信发送失败",
                    provider_code=provider_code,
                ) from exc
            raise SmsProviderUnavailable(
                "阿里云短信服务暂不可用",
                provider_status="NETWORK_ERROR",
            ) from exc
        body = getattr(response, "body", None)
        code_value = str(getattr(body, "code", "") or "")
        message = str(getattr(body, "message", "") or "")
        request_id = str(getattr(body, "request_id", "") or "")
        biz_id = str(getattr(body, "biz_id", "") or "")
        message_fingerprint = sensitive_fingerprint({"message": message})[:16]
        if code_value != "OK":
            logger.warning(
                "阿里云短信发送被拒绝",
                extra={
                    "event": "sms.aliyun.send_rejected",
                    "sms_provider": "ALIYUN",
                    "provider_code": code_value,
                    "provider_message_fingerprint": message_fingerprint,
                    "provider_request_id": request_id,
                },
            )
            raise SmsProviderError(
                message or "阿里云短信发送失败",
                provider_code=code_value,
            )
        logger.info(
            "阿里云短信发送成功",
            extra={
                "event": "sms.aliyun.send_succeeded",
                "sms_provider": "ALIYUN",
                "provider_code": code_value,
                "provider_request_id": request_id,
                "provider_message_id": biz_id,
            },
        )
        return SmsSendResult(
            provider_request_id=request_id,
            provider_message_id=biz_id,
            status="SENT",
        )
