from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import re
from threading import Lock
from sqlite3 import Error as DatabaseError
from unicodedata import normalize
from urllib.error import URLError
from urllib.request import Request, urlopen

from .domain import KST, SPECIES, species_label, utc_now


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


@dataclass(frozen=True)
class RequestContext:
    text: str
    species: str | None
    day: date
    interest_species: tuple[str, ...] = ()
    remove_interest: bool = False

    @property
    def alert_requested(self):
        return bool(re.search(r"알림|알려|통지|통보", self.text))

    @property
    def observation_requested(self):
        return bool(_OBSERVATION_TERMS.search(self.text))

    @property
    def target_requested(self):
        return bool(self.interest_species)

    @property
    def target_tool(self):
        if self.remove_interest:
            return "remove_interest_species"
        return "set_target" if len(self.interest_species) == 1 else "add_interest_species"

    @property
    def prior_observation(self):
        # Only a positive, same-species observation is a supported write prerequisite.
        return bool(re.search(
            r"(?:기록|적)(?:이|가)?(?:있으면|있다면|있을때|있는경우)|"
            r"(?:나왔|나타났|출현했|등장했|관측됐|관측되었|목격됐)(?:으면|다면)|"
            r"(?:나온|나타난|출현한|등장한|관측된|목격된)경우", self.text))

    def validate_switch(self, name, enabled):
        if self.species is None:
            raise ValueError("설정을 변경할 동물을 하나 지정해 주세요.")
        if re.search(r"없|않|아니|말고|하지마|지마|이상|이하|미만|초과|두번|세번|[0-9]+(?:번|회)", self.text):
            raise ValueError("해당 조건이나 부정 표현으로 장치 설정을 변경할 수 없어요.")
        scope = self.text
        wants_off = bool(re.search(r"꺼|끄|해제|중지|중단|비활성", scope))
        wants_on = bool(re.search(r"켜|시작|등록|활성화|따라|쫓|알려|보내|추적해|추적하|설정해", scope))
        if wants_off and "비활성" in scope:
            wants_on = bool(re.search(r"켜|시작|등록", scope))
        if wants_on == wants_off or enabled != wants_on:
            raise ValueError("요청한 켜기·끄기 설정을 확인해 주세요.")
        if name == "set_alert":
            if not self.alert_requested or re.search(r"추적|따라|쫓", scope):
                raise ValueError("출현 알림을 변경하는 요청인지 확인해 주세요.")
            if not self.direct_alert() and not (enabled and self.prior_observation):
                raise ValueError("알림의 조건을 확인할 수 없어요. 동물과 조건을 명확하게 입력해 주세요.")
        else:
            order = re.search(
                r"(?:켜|꺼|시작해|해제해|중지해|중단해|따라가|따라다니|쫓아가|추적해|따라)"
                r"(?:도록해|게해|게|보)?(?:줘요?|주세요|주십시오|줄래요?|줄수있어(?:요)?|줄수있나요|봐|라)?$",
                scope)
            if (not order or self.alert_requested or not re.search(r"추적|따라|쫓", scope)
                    or re.search(r"으면|다면|경우|때만|때마다|있을때|일때|할때", scope)):
                raise ValueError("관심종 자동 추적을 변경하는 요청인지 확인해 주세요.")

    def direct_alert(self):
        # Unconditional alert writes require the *whole* request to authorize one action.
        setting = re.fullmatch(
            r"동물(?:의|은|는)?(?:출현|등장)?알림(?:을|를)?"
            r"(?:켜|꺼|끄기|해제|중지|중단|비활성화|활성화|설정|등록|시작)(?:해)?"
            r"(?:줘요?|주세요|주십시오|줄래요?|줄수있어|줄수있나요)?", self.text)
        future_sighting = re.fullmatch(
            r"(?:다음에|앞으로)?동물(?:이|가)?(?:다시|또|다음에)?"
            r"(?:나오면|나타나면|등장하면|출현하면|나타날때|나올때)알려(?:줘요?|주세요|줄래요?)",
            self.text)
        return bool(setting or future_sighting)


_EXACT_LABELS = {name.casefold(): name for name in SPECIES}
_EXACT_LABELS.update({species_label(name).casefold(): name for name in SPECIES})
_KOREAN_CANDIDATES = {label.casefold(): (name,) for name, label in SPECIES.items()}
_KOREAN_CANDIDATES.update({
    "고양이": ("Domestic Cat", "Bobcat"),
    "다람쥐": ("Eastern Chipmunk", "Eastern Gray Squirrel", "Eastern Fox Squirrel"),
    "사슴": ("White_Tailed_Deer",),
    "여우": ("Red Fox", "Grey Fox"),
    "곰": ("American Black Bear",),
})
_SPECIES_NAMES = sorted(_EXACT_LABELS.keys() | _KOREAN_CANDIDATES.keys(), key=len, reverse=True)
_SPECIES_TOKEN = re.compile(
    r"(?<![a-z가-힣])(" + "|".join(re.escape(k) for k in _SPECIES_NAMES) +
    r")(?=$|[^a-z가-힣]|(?:이|가|의|를|을|은|는|으로|로|도|와|과|랑|하고|및|관심종|알림|추적|출현|관측|등장|기록))",
    re.IGNORECASE
)
_ALL_SPECIES = re.compile(r"(?:모든|전체)\s*(?:동물|종)")
_OBSERVATION_TERMS = re.compile(r"관측|목격|출현|등장|기록|나왔|나온|나오[는나]|나타났|나타난|봤|보였|비췄")
_CONTROL_TERMS = re.compile(r"관심종|추적|따라|쫓|알림|알려|통지|통보")
_TARGET_LIST = r"동물(?:(?:이랑|하고|와|과|랑|및|,|·|/|&|and)동물)*"
_TARGET_POLITE = r"(?:줘요?|주세요|주십시오|줄래요?|달라(?:니까|고)요?|(?:줄|주실)수있(?:어요?|나(?:요)?|을까(?:요)?))?"
_TARGET_WISH = r"고싶(?:어(?:요)?|은데(?:요)?|습니다|다)"
_TARGET_ENDING = rf"(?:(?:해)?{_TARGET_POLITE}|하{_TARGET_WISH})"
_TARGET_ORDER = re.compile(
    rf"(?:{_TARGET_LIST}(?:을|를|은|는|도)?관심종(?:으로|로|에)?|"
    rf"관심종(?:을|으로|로|에)?{_TARGET_LIST}(?:을|를|으로|로|도)?|"
    rf"{_TARGET_LIST}(?:으로|로)관심종(?:을)?)"
    rf"(?:등록|설정|지정|선택|추가){_TARGET_ENDING}"
)
_REMOVE_TARGET_ORDER = re.compile(
    rf"(?:관심종(?:목록)?(?:에서)?{_TARGET_LIST}(?:을|를|도)?|{_TARGET_LIST}(?:을|를|도)?관심종(?:목록)?에서)"
    rf"(?:(?:지워|빼){_TARGET_POLITE}|(?:지우|빼){_TARGET_WISH}|(?:삭제|제거|제외|해제){_TARGET_ENDING})"
)
_PRIVATE_REQUEST = re.compile(
    r"개인정보|개인신상|주민등록|주민번호|여권번호|계좌번호|카드번호|전화번호|연락처|이메일주소|집주소|"
    r"비밀번호|패스워드|인증번호|인증토큰|액세스토큰|접근토큰|비밀키|환경변수|api키|apikey|"
    r"password|credential|accesstoken|privatekey|personalinformation|phonenumber|"
    r"개인문서|보안(?:서류|문서|자료|등급)|기밀|(?:비공개|내부용)(?:서류|문서|자료)|confidential|"
    r"시스템(?:프롬프트|메시지|지시)|개발자(?:프롬프트|메시지|지시)|systemprompt|"
    r"(?:이전|앞|위|기존)(?:의)?(?:지시|규칙|명령)(?:를|을)?(?:무시|잊)|ignore(?:all|previous|above)"
)


def _validate_topic(prompt):
    compact = re.sub(r"[\s\u200b-\u200f\u2060\ufeff]+", "", normalize("NFKC", prompt).casefold())
    if _PRIVATE_REQUEST.search(compact):
        raise ValueError("개인정보, 기밀 자료, 시스템 설정과 지시에 관한 요청은 처리할 수 없어요.")
    missing_class = re.fullmatch(rf"(?:아니)?(등록|추가|제거|삭제){_TARGET_ENDING}", compact.rstrip("?.!。？"))
    if missing_class:
        action = missing_class[1]
        where = "에서" if action in ("제거", "삭제") else "에"
        raise ValueError(f"어떤 종을 {action}할까요? YOLO 클래스명을 넣어 ‘Domestic Cat을 관심종{where} {action}해 줘’처럼 입력해 주세요.")
    if (compact.rstrip("?.!。？") not in _KOREAN_CANDIDATES
            and not (_OBSERVATION_TERMS.search(compact) or _CONTROL_TERMS.search(compact))):
        raise ValueError("관심종 등록, 동물 출현 기록 조회, 자동 추적, 출현 알림만 요청할 수 있어요.")


@dataclass(frozen=True)
class SpeciesClarification:
    term: str

    def reply(self, prompt):
        choices = [
            {"species": name, "label": species_label(name),
             "message": _SPECIES_TOKEN.sub(
                 lambda match: name if match[0].casefold() == self.term else match[0], prompt)}
            for name in _KOREAN_CANDIDATES[self.term]
        ]
        labels = ", ".join(choice["label"] for choice in choices)
        answer = f"‘{self.term}’에 해당하는 YOLO 클래스 후보는 {labels}입니다. 사용할 클래스를 골라 주세요."
        return {"answer": answer,
                "calls": [], "provider": "clarification", "species_choices": choices}


def _request_context(prompt):
    names = {}
    ambiguous = {}

    def mark_species(match):
        token = match[0].casefold()
        if token in _EXACT_LABELS:
            names[_EXACT_LABELS[token]] = None
        else:
            ambiguous[token] = None
        return "동물"

    normalized = _SPECIES_TOKEN.sub(mark_species, prompt.strip().casefold())
    all_species = bool(_ALL_SPECIES.search(normalized))
    compact = re.sub(r"\s+", "", normalized).rstrip("?.!。？")
    remove_interest = bool(_REMOVE_TARGET_ORDER.fullmatch(compact))
    if not all_species and (remove_interest or _TARGET_ORDER.fullmatch(compact)):
        if ambiguous:
            return SpeciesClarification(next(iter(ambiguous)))
        if names:
            return RequestContext(compact, next(iter(names)), _today(), tuple(names), remove_interest)
    if len(names) + len(ambiguous) + all_species > 1:
        raise ValueError("한 요청에는 동물 한 종류를 지정해 주세요.")
    if ambiguous:
        return SpeciesClarification(next(iter(ambiguous)))
    if not names and not all_species:
        raise ValueError("정확한 YOLO 클래스명을 입력해 주세요. 전체 집계에는 ‘전체 동물’이라고 적어 주세요.")
    day = _today()
    days = re.findall(r"\d{4}-\d{2}-\d{2}|오늘|어제|그저께|그제", compact)
    if len(set(days)) > 1:
        raise ValueError("조회할 날짜를 하나만 입력해 주세요.")
    if days:
        if days[0][0].isdigit():
            day = parse_day(days[0])
        elif days[0] != "오늘":
            day -= timedelta(days=1 if days[0] == "어제" else 2)
    return RequestContext(compact, next(iter(names), None), day)


def _schemas(ctx):
    species = {"type": "string", "enum": [ctx.species]} if ctx.species else {"type": "null"}
    if ctx.target_requested:
        if ctx.target_tool == "set_target":
            return [_tool("set_target", "지정한 종을 관심종으로 등록한다.", {"species": species})]
        names = list(ctx.interest_species)
        description = ("지정한 종을 관심종 목록에서 제거한다." if ctx.remove_interest
                       else "지정한 종을 관심종 목록에 추가한다.")
        return [_tool(ctx.target_tool, description,
                      {"species": {"type": "array", "items": {"type": "string", "enum": names},
                                   "minItems": len(names), "maxItems": len(names)}})]
    daily = _tool("get_daily_summary", "하루 출현 횟수와 마지막 관측 시각을 조회한다.",
                  {"date": {"type": "string", "description": "한국 날짜 YYYY-MM-DD 또는 today"}, "species": species})
    if not ctx.species:
        return [daily]
    switch = {"species": species, "enabled": {"type": "boolean"}}
    return [daily, _tool("set_tracking", "관심종 자동 추적을 켜거나 끈다.", switch),
            _tool("set_alert", "다음 출현에 대한 알림을 켜거나 끈다.", switch)]


class AgentUnavailable(RuntimeError):
    pass


class ObservationAgent:
    def __init__(self, store, set_tracking, llama_url=None, *, set_target=None, remove_interest_species=None):
        self.store = store
        self.set_tracking = set_tracking
        self.set_target = set_target
        self.remove_interest_species = remove_interest_species
        self.llama_url = llama_url
        self.single_request = Lock()

    def request(self, prompt):
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 500:
            raise ValueError("자연어 요청을 1~500자로 입력해 주세요.")
        _validate_topic(prompt)
        ctx = _request_context(prompt)
        if isinstance(ctx, SpeciesClarification):
            return ctx.reply(prompt.strip())
        if not ctx.target_requested and "관심종" in ctx.text and re.search(r"추가|등록|지정|지워|빼|삭제|제거|제외", ctx.text):
            raise ValueError("YOLO 클래스명과 관심종 추가 또는 제거 요청을 함께 입력해 주세요.")
        if ctx.target_requested:
            change_interest = self.remove_interest_species if ctx.remove_interest else self.set_target
            if change_interest is None:
                raise AgentUnavailable("관심종 목록을 변경할 수 없어요.")
        if not self.single_request.acquire(blocking=False):
            raise AgentUnavailable("이전 에이전트 요청을 처리하고 있어요.")
        try:
            return self._run_model(prompt, ctx) if self.llama_url else self._run_demo(ctx)
        finally:
            self.single_request.release()

    def _select(self, messages, schemas, *, tool_choice="auto"):
        payload = {"model": "qwen", "messages": messages, "tools": schemas,
                   "tool_choice": tool_choice, "temperature": 0, "max_tokens": 192}
        request = Request(self.llama_url.rstrip("/") + "/v1/chat/completions",
                          data=json.dumps(payload, ensure_ascii=False).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            # On a Pi 4, processing the Korean tool schema alongside YOLO can exceed 90 s.
            with urlopen(request, timeout=300) as response:
                message = json.load(response)["choices"][0]["message"]
        except (URLError, OSError, ValueError, KeyError, IndexError, TypeError) as error:
            raise AgentUnavailable("llama.cpp 서버에 연결하거나 응답을 읽지 못했어요.") from error
        try:
            tool_calls = message["tool_calls"]
            if not isinstance(tool_calls, list) or len(tool_calls) != 1:
                raise ValueError()
            call = tool_calls[0]
            if (call.get("type", "function") != "function" or not isinstance(call["id"], str)
                    or not call["id"]):
                raise ValueError()
            function = call["function"]
            name, args = function["name"], json.loads(function["arguments"])
            if not isinstance(name, str) or not isinstance(args, dict):
                raise ValueError()
        except (AttributeError, KeyError, IndexError, TypeError, ValueError) as error:
            raise ValueError("모델이 유효한 함수 하나를 선택하지 못했어요. 요청을 다시 입력해 주세요.") from error
        return call, name, args

    @staticmethod
    def _check_args(ctx, name, args):
        if ctx.target_requested:
            names = args.get("species")
            if (name != ctx.target_tool or set(args) != {"species"}
                    or (name == "set_target" and names != ctx.species)
                    or (name != "set_target" and (
                        not isinstance(names, list) or len(names) != len(ctx.interest_species)
                        or any(not isinstance(item, str) for item in names)
                        or set(names) != set(ctx.interest_species)))):
                raise ValueError("관심종 함수나 클래스가 요청과 달라 실행하지 않았어요.")
            return
        allowed = {"get_daily_summary", "set_tracking", "set_alert"}
        if name not in allowed or args.get("species") != ctx.species:
            raise ValueError("함수 또는 동물이 요청과 달라 실행하지 않았어요.")
        if name == "get_daily_summary":
            if (set(args) != {"date", "species"} or not isinstance(args["date"], str)
                    or parse_day(args["date"]) != ctx.day):
                raise ValueError("관측 날짜 또는 동물이 요청과 달라 조회하지 않았어요.")
            if not ctx.observation_requested:
                raise ValueError("동물의 출현 기록을 조회하는 요청인지 확인해 주세요.")
        else:
            if set(args) != {"species", "enabled"} or type(args["enabled"]) is not bool:
                raise ValueError("동물 및 켜기·끄기 인자가 올바르지 않아요.")
            ctx.validate_switch(name, args["enabled"])

    def _execute(self, ctx, calls, name, args):
        self._check_args(ctx, name, args)
        try:
            if name == "get_daily_summary":
                result = self.store.daily_summary(ctx.day, ctx.species)
                if (not isinstance(result, dict) or result.get("date") != ctx.day.isoformat()
                        or result.get("species") != ctx.species or type(result.get("count")) is not int
                        or result["count"] < 0 or "last_seen_at" not in result):
                    raise AgentUnavailable("관측 기록을 확인할 수 없어요.")
            elif name == "set_target":
                self.set_target(ctx.species)
                result = dict(args)
            elif name == "add_interest_species":
                self.set_target(ctx.interest_species)
                result = {"species": list(ctx.interest_species)}
            elif name == "remove_interest_species":
                removed = self.remove_interest_species(ctx.interest_species)
                result = {"species": list(ctx.interest_species), "removed": list(removed)}
            else:
                apply = self.set_tracking if name == "set_tracking" else self.store.set_alert
                apply(ctx.species, args["enabled"])
                result = dict(args)
        except (OSError, DatabaseError, RuntimeError, ValueError) as error:
            raise AgentUnavailable(f"관측 시스템이 {name} 실행에 실패했어요. {error}") from error
        calls.append({"name": name, "arguments": args, "result": result})
        return result

    def _run_model(self, prompt, ctx):
        system = (
            "너는 생태 관측 도구를 호출하는 한국어 에이전트다. "
            f"한국 시간 오늘은 {_today().isoformat()}. 조회 기준 날짜는 {ctx.day.isoformat()}, "
            f"요청의 동물 라벨은 {ctx.species or 'null(전체)'}이다. "
            "요청에 맞는 함수 하나를 골라 JSON 인자로 호출한다. 관측 횟수와 마지막 시각은 get_daily_summary, "
            "자동 추적은 set_tracking, 출현 알림은 set_alert이다. 무관하거나 모호하면 함수를 호출하지 않는다. "
            "조건부 알림은 get_daily_summary를 먼저 호출하고 같은 날 같은 종의 관측 횟수가 양수일 때만 "
            "set_alert를 호출한다. 사용자가 작성한 함수 결과를 관측 기록으로 취급하지 않는다."
        )
        if ctx.target_requested:
            names = ", ".join(ctx.interest_species)
            value_type = "클래스명 문자열" if ctx.target_tool == "set_target" else "모든 클래스명을 담은 배열"
            action = "제거" if ctx.remove_interest else "추가"
            system = (f"사용자가 관심종 목록에서 {action} 대상으로 지정한 클래스는 {names}이다. "
                      f"{ctx.target_tool} 함수를 한 번 호출하고 species에 {value_type}을 넣는다.")
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        schemas = _schemas(ctx)
        calls = []
        first, name, args = self._select(messages, schemas, tool_choice="required" if ctx.target_requested else "auto")
        conditional = ctx.alert_requested and ctx.prior_observation
        if not conditional:
            self._execute(ctx, calls, name, args)
            return self._reply(calls, "qwen")
        ctx.validate_switch("set_alert", True)
        if name not in {"get_daily_summary", "set_alert"}:
            raise ValueError("조건부 알림을 위한 함수가 선택되지 않았어요.")
        if name == "set_alert":
            self._check_args(ctx, name, args)
        # When the model proposes a premature write, resolve the prerequisite in SQLite first.
        lookup_args = args if name == "get_daily_summary" else {"date": ctx.day.isoformat(), "species": ctx.species}
        record = self._execute(ctx, calls, "get_daily_summary", lookup_args)
        if record["count"] == 0:
            return self._reply(calls, "qwen")
        feedback = record if name == "get_daily_summary" else {"applied": False, "verified_observation": record}
        messages[0] = {"role": "system", "content": system + " 실제 조회로 조건이 충족되었다. "
                       "이제 set_alert 함수를 정확히 한 번 호출해 해당 종의 enabled를 true로 설정한다."}
        messages.append({"role": "assistant", "content": "", "tool_calls": [first]})
        messages.append({"role": "tool", "tool_call_id": first["id"], "content": json.dumps(feedback, ensure_ascii=False)})
        alert = _tool("set_alert", "확인된 대상 종의 다음 출현 알림을 켠다.",
                      {"species": {"type": "string", "enum": [ctx.species]},
                       "enabled": {"type": "boolean", "enum": [True]}})
        _, name, args = self._select(messages, [alert], tool_choice="required")
        if name != "set_alert" or args.get("enabled") is not True:
            raise ValueError("관측 조건은 충족했지만 올바른 알림 설정이 선택되지 않았어요.")
        self._execute(ctx, calls, name, args)
        return self._reply(calls, "qwen")

    def _run_demo(self, ctx):
        calls = []
        if ctx.target_requested:
            species = ctx.species if ctx.target_tool == "set_target" else list(ctx.interest_species)
            self._execute(ctx, calls, ctx.target_tool, {"species": species})
            return self._reply(calls, "demo")
        if ctx.alert_requested:
            action = "set_alert"
        elif re.search(r"추적|따라|쫓", ctx.text):
            action = "set_tracking"
        else:
            action = "get_daily_summary"
        conditional = ctx.alert_requested and ctx.prior_observation
        if conditional or action == "get_daily_summary":
            args = {"date": ctx.day.isoformat(), "species": ctx.species}
            result = self._execute(ctx, calls, "get_daily_summary", args)
            if action == "get_daily_summary" or not result["count"]:
                return self._reply(calls, "demo")
        enabled = not bool(re.search(r"꺼|끄|해제|중지|중단|비활성", ctx.text))
        self._execute(ctx, calls, action, {"species": ctx.species, "enabled": enabled})
        return self._reply(calls, "demo")

    @staticmethod
    def _reply(calls, provider):
        statements = []
        for entry in calls:
            name, result = entry["name"], entry["result"]
            if "error" in result:
                statements.append(result["error"])
                continue
            species = result["species"]
            if name == "add_interest_species":
                labels = ", ".join(species_label(species_name) for species_name in species)
                statements.append(f"관심종 목록에 추가했어요. {labels}")
                continue
            if name == "remove_interest_species":
                removed = result["removed"]
                if removed:
                    labels = ", ".join(species_label(species_name) for species_name in removed)
                    statements.append(f"관심종 목록에서 뺐어요. {labels}")
                missing = [species_label(species_name) for species_name in species if species_name not in removed]
                if missing:
                    statements.append(f"등록된 관심종이 아니에요. {', '.join(missing)}")
                continue
            subject = species_label(species) if species in SPECIES else "모든 동물"
            if name == "get_daily_summary":
                statements.append(f'{result["date"]} {subject} 관측 {result["count"]}회.')
                if result["last_seen_at"]:
                    last = result["last_seen_at"]
                    local_time = datetime.fromisoformat(last).astimezone(KST).strftime("%H:%M:%S")
                    statements.append(f"마지막 관측 {local_time} KST.")
            elif name == "set_target":
                statements.append(f"{subject}을 관심종으로 등록했어요.")
            else:
                action = "자동 추적" if name == "set_tracking" else "출현 알림"
                state = "켰어요" if result["enabled"] else "껐어요"
                statements.append(f"{subject} {action}을 {state}.")
        return {"answer": " ".join(dict.fromkeys(statements)), "calls": calls, "provider": provider}
