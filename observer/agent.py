from datetime import date, datetime
import json
import re
from threading import Lock
from urllib.error import URLError
from urllib.request import Request, urlopen

from .domain import KST, SPECIES, utc_now


def _today():
    return utc_now().astimezone(KST).date()


def parse_day(value):
    if value is None or value == "today":
        return _today()
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("날짜를 YYYY-MM-DD 형식으로 입력해 주세요.")
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("유효한 날짜를 입력해 주세요.") from error


def _tool(name, description, properties):
    return {
        "type": "function",
        "function": {
            "name": name, "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "required": list(properties), "additionalProperties": False},
        },
    }


_SPECIES = {"type": "string", "enum": list(SPECIES)}
_SWITCH = {"species": _SPECIES, "enabled": {"type": "boolean"}}
TOOLS = [
    _tool("set_tracking", "Set the target species and turn automatic tracking on or off.", _SWITCH),
    _tool("get_daily_summary", "Count animal appearances on a date in Korea time.",
          {"date": {"type": "string", "description": "YYYY-MM-DD or today"},
           "species": {"anyOf": [_SPECIES, {"type": "null"}]}}),
    _tool("set_alert", "Turn appearance alerts for a species on or off.", _SWITCH),
]


class AgentUnavailable(RuntimeError):
    pass


class ObservationAgent:
    def __init__(self, store, set_tracking, llama_url=None):
        self.store = store
        self.set_tracking = set_tracking
        self.llama_url = llama_url
        self.single_request = Lock()

    def _execute(self, name, args):
        if not isinstance(args, dict):
            raise ValueError("함수 인자는 JSON 객체여야 해요.")
        species = args.get("species")
        if species is not None and (not isinstance(species, str) or species not in SPECIES):
            raise ValueError("지원하는 동물 이름을 입력해 주세요.")
        if name == "get_daily_summary":
            if set(args) - {"date", "species"}:
                raise ValueError("관측 조회 인자를 확인해 주세요.")
            return self.store.daily_summary(parse_day(args.get("date")), species)
        if name not in {"set_tracking", "set_alert"}:
            raise ValueError("지원하지 않는 함수예요.")
        if set(args) != {"species", "enabled"} or species is None or type(args["enabled"]) is not bool:
            raise ValueError("동물 이름과 켜기·끄기 설정을 확인해 주세요.")
        enabled = args["enabled"]
        if name == "set_tracking":
            self.set_tracking(species, enabled)
        else:
            self.store.set_alert(species, enabled)
        return {"species": species, "enabled": enabled}

    def request(self, prompt):
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 500:
            raise ValueError("자연어 요청을 1~500자로 입력해 주세요.")
        if not self.single_request.acquire(blocking=False):
            raise AgentUnavailable("이전 에이전트 요청을 처리하고 있어요.")
        try:
            if self.llama_url:
                return self._run_model(prompt)
            return self._run_demo(prompt)
        finally:
            self.single_request.release()

    def _run_demo(self, prompt):
        candidates = sorted(SPECIES.items(), key=lambda pair: -len(pair[1]))
        species = next((name for name, label in candidates
                        if label in prompt or name.lower() in prompt.lower()), None)
        enabled = not any(word in prompt for word in ("꺼", "끄", "중지", "해제"))
        today = re.search(r"\d{4}-\d{2}-\d{2}", prompt)
        lookup = {"date": today[0] if today else "today", "species": species}
        calls = []

        def call(name, args):
            result = self._execute(name, args)
            calls.append({"name": name, "arguments": args, "result": result})
            return result

        if "알림" in prompt or "알려" in prompt:
            if species is None:
                raise ValueError("알림을 설정할 동물 이름을 입력해 주세요.")
            conditional = re.search(r"나왔으면|나왔다면|기록이 있으면|등장했으면", prompt)
            if not conditional or call("get_daily_summary", lookup)["count"] > 0:
                call("set_alert", {"species": species, "enabled": enabled})
        elif "추적" in prompt or "따라" in prompt:
            if species is None:
                raise ValueError("추적할 동물 이름을 입력해 주세요.")
            call("set_tracking", {"species": species, "enabled": enabled})
        elif any(word in prompt for word in ("몇 번", "몇번", "요약", "기록", "관측")):
            call("get_daily_summary", lookup)
        else:
            raise ValueError("동물 추적, 일일 관측 조회, 알림 요청을 입력해 주세요.")
        return self._reply(calls, "demo")

    def _run_model(self, prompt):
        system = (
            f"한국어 생태 관측 도구를 사용한다. 오늘은 한국 시간 {_today()}이다. "
            "동물 이름을 열거된 영문 라벨로 보낸다. 조건부 알림에서는 get_daily_summary를 먼저 호출하고, "
            "같은 날 같은 종의 관측 횟수가 1 이상일 때만 set_alert를 호출한다. "
            "질문에 필요한 도구만 호출한다. 관측 기록과 조건 중 모르는 값은 추정하지 않는다."
        )
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        calls = []
        conditional = bool(re.search(r"으면|다면|경우|(?i:\bif\b)", prompt))
        expected_day = re.search(r"\d{4}-\d{2}-\d{2}", prompt)
        expected_date = expected_day[0] if expected_day else _today().isoformat()
        for _ in range(4):
            request = Request(
                self.llama_url.rstrip("/") + "/v1/chat/completions",
                data=json.dumps({"model": "qwen", "messages": messages, "tools": TOOLS,
                                 "tool_choice": "auto", "temperature": 0, "max_tokens": 192}).encode(),
                headers={"Content-Type": "application/json"},
            )
            try:
                with urlopen(request, timeout=90) as response:
                    message = json.load(response)["choices"][0]["message"]
                if not isinstance(message, dict):
                    raise ValueError("invalid model response")
            except (URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as error:
                if calls:
                    return self._reply(calls, "qwen")
                raise AgentUnavailable("llama.cpp 서버에 연결하거나 응답을 읽지 못했어요.") from error
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                if calls:
                    return self._reply(calls, "qwen")
                raise ValueError("실행할 함수가 선택되지 않았어요. 동물과 원하는 작업을 입력해 주세요.")
            messages.append({"role": "assistant", "content": message.get("content") or "",
                             "tool_calls": tool_calls})
            for tool_call in tool_calls[:3]:
                try:
                    function = tool_call["function"]
                    name = function["name"]
                    args = json.loads(function["arguments"])
                    call_id = tool_call["id"]
                    if not isinstance(name, str) or not isinstance(args, dict):
                        raise ValueError("invalid tool call")
                except (KeyError, TypeError, ValueError) as error:
                    raise AgentUnavailable("모델이 잘못된 함수 호출 형식을 반환했어요.") from error
                if conditional and name != "get_daily_summary" and not (
                    name == "set_alert" and args.get("enabled") is True and
                    any(item["name"] == "get_daily_summary" and
                        item["result"]["date"] == expected_date and
                        item["result"]["species"] == args.get("species") and
                        item["result"]["count"] > 0 for item in calls)
                ):
                    result = {"error": "요청 조건을 먼저 확인해야 해요."}
                else:
                    duplicate = next((item for item in calls if item["name"] == name
                                      and item["arguments"] == args and "error" not in item["result"]), None)
                    try:
                        result = duplicate["result"] if duplicate else self._execute(name, args)
                    except (ValueError, RuntimeError) as error:
                        result = {"error": str(error)}
                calls.append({"name": name, "arguments": args, "result": result})
                messages.append({"role": "tool", "tool_call_id": call_id, "content": json.dumps(result)})
            if any(item["name"] != "get_daily_summary" and "error" not in item["result"] for item in calls):
                break
        return self._reply(calls, "qwen")

    @staticmethod
    def _reply(calls, provider):
        statements = []
        for entry in calls:
            name, result = entry["name"], entry["result"]
            if "error" in result:
                statements.append(result["error"])
                continue
            subject = SPECIES.get(result["species"], "모든 동물")
            if name == "get_daily_summary":
                statements.append(f'{result["date"]} {subject} 관측 {result["count"]}회.')
                if result["last_seen_at"]:
                    last = result["last_seen_at"]
                    local_time = datetime.fromisoformat(last).astimezone(KST).strftime("%H:%M:%S")
                    statements.append(f"마지막 관측 {local_time} KST.")
            else:
                action = "자동 추적" if name == "set_tracking" else "출현 알림"
                state = "켰어요" if result["enabled"] else "껐어요"
                statements.append(f"{subject} {action}을 {state}.")
        return {"answer": " ".join(dict.fromkeys(statements)), "calls": calls, "provider": provider}
