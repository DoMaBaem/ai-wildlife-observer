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
    question: bool = False
    interest_removals: tuple[str, ...] = ()
    day_argument: str = "today"

    @property
    def alert_requested(self):
        return bool(re.search(_APPEARANCE_TERMS, self.text))

    @property
    def observation_requested(self):
        return bool(_OBSERVATION_TERMS.search(self.text))

    @property
    def tracking_requested(self):
        return bool(_TRACKING_TERMS.search(self.text))

    @property
    def target_requested(self):
        return bool(self.interest_species)

    @property
    def target_tool(self):
        if self.interest_removals:
            return "update_interest_species"
        if self.remove_interest:
            return "remove_interest_species"
        return "set_target" if len(self.interest_species) == 1 else "add_interest_species"

    @property
    def tracking_enabled(self):
        if self.species is None or (self.question and not _TRACKING_QUESTION_REQUEST.search(self.text)):
            return None
        if _START_TRACKING.fullmatch(self.text):
            return True
        if _STOP_TRACKING.fullmatch(self.text):
            return False
        return None

    @property
    def stops_and_removes_interest(self):
        return (self.species is not None
                and (not self.question or _TRACKING_QUESTION_REQUEST.search(self.text) is not None)
                and _STOP_AND_REMOVE_INTEREST.fullmatch(self.text) is not None)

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
        if name == "set_tracking":
            if self.tracking_enabled is not enabled:
                raise ValueError(_TRACKING_REQUEST_HELP)
            return
        if re.search(r"없|않|아니|말고|하지마|지마|이상|이하|미만|초과|두번|세번|[0-9]+(?:번|회)", self.text):
            raise ValueError("해당 조건이나 부정 표현으로 장치 설정을 변경할 수 없어요.")
        scope = self.text
        wants_off = bool(re.search(r"꺼|끄|해제|중지|중단|비활성", scope))
        wants_on = bool(re.search(r"켜|시작|등록|활성화|따라|쫓|알려|보내|추적해|추적하|설정해", scope))
        if wants_off and "비활성" in scope:
            wants_on = bool(re.search(r"켜|시작|등록", scope))
        if wants_on == wants_off or enabled != wants_on:
            raise ValueError("요청한 켜기·끄기 설정을 확인해 주세요.")
        if not self.alert_requested or re.search(r"추적|따라|쫓", scope):
            raise ValueError("출현 표시를 변경하는 요청인지 확인해 주세요.")
        if not self.direct_alert() and not (enabled and self.prior_observation):
            raise ValueError("출현 표시 조건을 확인할 수 없어요. 동물과 조건을 명확하게 입력해 주세요.")

    def direct_alert(self):
        # Unconditional alert writes require the *whole* request to authorize one action.
        setting = re.fullmatch(
            r"동물(?:의|은|는)?(?:(?:출현|등장)?알림|(?:출현|등장)표시)(?:을|를)?"
            r"(?:켜|꺼|끄기|해제|중지|중단|비활성화|활성화|설정|등록|시작)(?:해)?"
            r"(?:줘요?|주세요|주십시오|줄래요?|줄수있어|줄수있나요)?", self.text)
        future_sighting = re.fullmatch(
            r"(?:다음에|앞으로)?동물(?:이|가)?(?:다시|또|다음에)?"
            r"(?:나오면|나타나면|등장하면|출현하면|나타날때|나올때)알려(?:줘요?|주세요|줄래요?)",
            self.text)
        return bool(setting or future_sighting)


_EXACT_LABELS = {name.casefold(): name for name in SPECIES}
_EXACT_LABELS.update({species_label(name).casefold(): name for name in SPECIES})
_EXACT_LABELS.update({SPECIES[name]: name for name in ("Domestic Cat", "Bobcat", "Chicken")})
_EXACT_LABELS.update({"집 고양이": "Domestic Cat", "집 domestic cat": "Domestic Cat"})
_KOREAN_CANDIDATES = {label.casefold(): (name,) for name, label in SPECIES.items()}
_KOREAN_CANDIDATES.update({
    "고양이": ("Domestic Cat", "Bobcat"),
    "다람쥐": ("Eastern Chipmunk", "Eastern Gray Squirrel", "Eastern Fox Squirrel"),
    "사슴": ("White_Tailed_Deer",),
    "여우": ("Red Fox", "Grey Fox"),
    "곰": ("American Black Bear",),
})
_SPECIES_NAMES = sorted(_EXACT_LABELS.keys() | _KOREAN_CANDIDATES.keys(), key=len, reverse=True)
_TARGET_TERM = r"(?:조사\s*대상\s*종|대상\s*종|관심\s*종)"
_SPECIES_TOKEN = re.compile(
    r"(?<![a-z가-힣])(" + "|".join(re.escape(k) for k in _SPECIES_NAMES) +
    rf")(?=$|[^a-z가-힣]|(?:이|가|의|를|을|은|는|으로|로|도|와|과|랑|하고|및|{_TARGET_TERM}|알림|추적|출현|관측|등장|기록))",
    re.IGNORECASE
)
_ALL_SPECIES = re.compile(r"(?:모든|전체)\s*(?:동물|종)")
_OBSERVATION_TERMS = re.compile(r"관측|목격|출현|등장|기록|나왔|나온|나오[는나]|나타났|나타난|봤|보였|비췄")
_APPEARANCE_TERMS = r"알림|알려|통지|통보|(?:출현|등장)표시"
_CONTROL_TERMS = re.compile(rf"{_TARGET_TERM}|추적|따라|쫓|{_APPEARANCE_TERMS}")
_TARGET_LIST = r"동물(?:(?:이랑|하고|와|과|랑|및|,|·|/|&|and)동물)*"
_POLITE_REQUEST = r"(?:줘요?|주세요|주십시오|줄래요?|달라(?:니까|고)?요?|(?:줄|주실)수있(?:어요?|나(?:요)?|을까(?:요)?))"
_TARGET_POLITE = rf"{_POLITE_REQUEST}?"
_TARGET_WISH = r"고싶(?:어(?:요)?|은데(?:요)?|습니다|다)"
_TARGET_ENDING = rf"(?:(?:해)?{_TARGET_POLITE}|하{_TARGET_WISH})"
_TRACKING_TERMS = re.compile(r"추적|따라|쫓")
_TRACKING_REQUEST_HELP = "‘Domestic Cat을 추적해 줘’ 또는 ‘Domestic Cat 자동 추적을 꺼 줘’처럼 입력해 주세요."
_TRACKING_QUESTION_REQUEST = re.compile(rf"(?:{_POLITE_REQUEST}|좀)$")
_TRACKING_SUBJECT = r"(?:이제|앞으로|지금부터|지금)?(?:카메라로)?동물(?:의|을|를|은|는|도)?(?:카메라로)?"
_TRACKING_ACTION = r"(?:자동(?:으로)?)?추적"
_TRACKING_POLITE = rf"(?:{_POLITE_REQUEST}|봐|라)?"
_START_TRACKING = re.compile(
    rf"{_TRACKING_SUBJECT}(?:{_TRACKING_ACTION}(?:해{_TRACKING_POLITE}|하{_TARGET_WISH}|"
    rf"(?:을|를)?(?:켜{_TRACKING_POLITE}|켜{_TARGET_WISH}|(?:시작|활성화){_TARGET_ENDING}))|"
    rf"(?:따라(?:가|다녀)?|쫓아가)(?:도록해|게해)?{_TRACKING_POLITE})"
)
_STOP_COMMAND = (rf"(?:좀)?(?:(?:꺼|멈춰|그만해){_TRACKING_POLITE}|(?:끄|멈추){_TARGET_WISH}|"
                 rf"(?:해제|중지|중단|비활성화){_TARGET_ENDING})")
_STOP_TRACKING = re.compile(rf"{_TRACKING_SUBJECT}{_TRACKING_ACTION}(?:을|를|만)?{_STOP_COMMAND}")
_REMOVE_INTEREST_COMMAND = rf"(?:좀)?(?:(?:지워|빼){_TARGET_POLITE}|(?:지우|빼){_TARGET_WISH}|(?:삭제|제거|제외|해제){_TARGET_ENDING})(?:좀)?"
_STOP_AND_REMOVE_INTEREST = re.compile(
    rf"{_TRACKING_SUBJECT}{_TRACKING_ACTION}(?:을|를)?"
    rf"(?:(?:끄|멈추|그만하|중지하|중단하)고|{_STOP_COMMAND})(?:,|그리고)?"
    rf"(?:{_TARGET_TERM}(?:목록)?에서)?(?:도)?{_REMOVE_INTEREST_COMMAND}"
)
_TARGET_ORDER = re.compile(
    rf"(?:{_TARGET_LIST}(?:을|를|은|는|도)?{_TARGET_TERM}(?:목록)?(?:으로|로|에)?|"
    rf"{_TARGET_TERM}(?:목록)?(?:을|으로|로|에)?{_TARGET_LIST}(?:을|를|으로|로|도)?|"
    rf"{_TARGET_LIST}(?:으로|로){_TARGET_TERM}(?:을)?)"
    rf"(?:등록|설정|지정|선택|추가){_TARGET_ENDING}"
)
_REMOVE_TARGET_ORDER = re.compile(
    rf"(?:{_TARGET_TERM}(?:목록)?(?:에서)?{_TARGET_LIST}(?:을|를|은|는|도)?|"
    rf"{_TARGET_LIST}(?:을|를|은|는|도)?{_TARGET_TERM}(?:목록)?에서)"
    rf"{_REMOVE_INTEREST_COMMAND}"
)
_SHORT_ADD_INTEREST = re.compile(rf"{_TARGET_LIST}(?:을|를|은|는|도)?(?:등록|추가){_TARGET_ENDING}")
_SHORT_REMOVE_INTEREST = re.compile(rf"{_TARGET_LIST}(?:을|를|은|는|도)?{_REMOVE_INTEREST_COMMAND}")
_INTEREST_CONNECTORS = {"주고": "줘", "하고": "해", "지우고": "지워", "빼고": "빼",
                        "그리고": "", ",": "", ".": ""}
_INTEREST_CONNECTOR = re.compile("|".join(re.escape(text) for text in _INTEREST_CONNECTORS))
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
        raise ValueError(f"어떤 종을 {action}할까요? YOLO 클래스명을 넣어 ‘Domestic Cat을 조사 대상종{where} {action}해 줘’처럼 입력해 주세요.")
    if (compact.rstrip("?.!。？") not in _KOREAN_CANDIDATES
            and not (_OBSERVATION_TERMS.search(compact) or _CONTROL_TERMS.search(compact))):
        normalized_names = _SPECIES_TOKEN.sub("동물", " ".join(prompt.casefold().split()))
        normalized_names = normalized_names.replace(" ", "").rstrip("?.!。？")
        if _interest_change_order(normalized_names) is None:
            raise ValueError("조사 대상종 등록, 동물 출현 기록 조회, 자동 추적, 출현 표시 설정만 요청할 수 있어요.")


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


def _interest_change_order(text):
    for join in _INTEREST_CONNECTOR.finditer(text):
        left = text[:join.start()] + _INTEREST_CONNECTORS[join[0]]
        right = text[join.end():]
        if ((_REMOVE_TARGET_ORDER.fullmatch(left) or _SHORT_REMOVE_INTEREST.fullmatch(left))
                and (_TARGET_ORDER.fullmatch(right) or _SHORT_ADD_INTEREST.fullmatch(right))):
            return left.count("동물"), True
        if ((_TARGET_ORDER.fullmatch(left) or _SHORT_ADD_INTEREST.fullmatch(left))
                and (_REMOVE_TARGET_ORDER.fullmatch(right) or _SHORT_REMOVE_INTEREST.fullmatch(right))):
            return left.count("동물"), False
    return None


def _request_context(prompt):
    names = {}
    ambiguous = {}
    mentions = []

    def mark_species(match):
        token = match[0].casefold()
        if token in _EXACT_LABELS:
            name = _EXACT_LABELS[token]
            names[name] = None
            mentions.append(name)
        else:
            ambiguous[token] = None
            mentions.append(None)
        return "동물"

    normalized = _SPECIES_TOKEN.sub(mark_species, " ".join(prompt.casefold().split()))
    all_species = bool(_ALL_SPECIES.search(normalized))
    compact = re.sub(r"\s+", "", normalized).rstrip("?.!。？")
    revision = _interest_change_order(compact)
    if not all_species and revision and compact.count("동물") == len(mentions):
        if ambiguous:
            return SpeciesClarification(next(iter(ambiguous)))
        split, remove_first = revision
        first, second = mentions[:split], mentions[split:]
        remove, add = (first, second) if remove_first else (second, first)
        if set(remove) & set(add):
            raise ValueError("같은 종을 한 번에 추가하고 뺄 수는 없어요. 어떤 변경을 할까요?")
        return RequestContext(compact, add[0], _today(), tuple(dict.fromkeys(add)),
                              interest_removals=tuple(dict.fromkeys(remove)))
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
    requested_on = _today()
    day = requested_on
    days = re.findall(r"\d{4}-\d{2}-\d{2}|오늘|어제|그저께|그제", compact)
    if len(set(days)) > 1:
        raise ValueError("조회할 날짜를 하나만 입력해 주세요.")
    if days:
        if days[0][0].isdigit():
            day = parse_day(days[0])
        elif days[0] != "오늘":
            day -= timedelta(days=1 if days[0] == "어제" else 2)
    return RequestContext(compact, next(iter(names), None), day,
                          question=normalized.rstrip(".!。").endswith(("?", "？")),
                          day_argument="today" if day == requested_on else day.isoformat())


def _schemas(ctx):
    species = {"type": "string", "enum": [ctx.species]} if ctx.species else {"type": "null"}
    if ctx.stops_and_removes_interest:
        return [_tool("stop_tracking_and_remove_interest", "자동 추적을 끄고 지정 종을 조사 대상종에서 뺀다.",
                      {"species": species})]
    if ctx.target_requested:
        if ctx.interest_removals:
            fields = {key: {"type": "array", "items": {"type": "string", "enum": list(names)},
                            "minItems": len(names), "maxItems": len(names)}
                      for key, names in (("add", ctx.interest_species), ("remove", ctx.interest_removals))}
            return [_tool("update_interest_species", "지정한 조사 대상종을 추가하고 제거한다.", fields)]
        if ctx.target_tool == "set_target":
            return [_tool("set_target", "지정한 종을 조사 대상종으로 등록한다.", {"species": species})]
        names = list(ctx.interest_species)
        description = ("지정한 종을 조사 대상종 목록에서 제거한다." if ctx.remove_interest
                       else "지정한 종을 조사 대상종 목록에 추가한다.")
        return [_tool(ctx.target_tool, description,
                      {"species": {"type": "array", "items": {"type": "string", "enum": names},
                                   "minItems": len(names), "maxItems": len(names)}})]
    daily = _tool("get_daily_summary", "일일 출현 횟수와 마지막 시각 조회",
                  {"date": {"type": "string", "enum": [ctx.day_argument]}, "species": species})
    if not ctx.species or (ctx.alert_requested and ctx.prior_observation):
        return [daily]
    switch = {"species": species, "enabled": {"type": "boolean"}}
    tracking_enabled = ctx.tracking_enabled
    if tracking_enabled is not None:
        tracking_description = "조사 대상종에 추가하고 자동 추적을 켠다." if tracking_enabled else "자동 추적을 끈다."
        return [_tool("set_tracking", tracking_description,
                      {**switch, "enabled": {"type": "boolean", "enum": [tracking_enabled]}})]
    tracking = _tool("set_tracking", "조사 대상종 자동 추적을 켜거나 끈다.", switch)
    alert = _tool("set_alert", "대시보드의 출현 표시를 켜거나 끈다.", switch)
    if ctx.direct_alert():
        return [alert]
    if ctx.observation_requested and not (ctx.tracking_requested or ctx.alert_requested):
        return [daily]
    return [daily, tracking, alert]


class AgentUnavailable(RuntimeError):
    pass


class ObservationAgent:
    def __init__(self, store, set_tracking, llama_url=None, *, set_target=None, remove_interest_species=None,
                 update_interest_species=None):
        self.store = store
        self.set_tracking = set_tracking
        self.set_target = set_target
        self.remove_interest_species = remove_interest_species
        self.update_interest_species = update_interest_species
        self.llama_url = llama_url
        self.single_request = Lock()

    def request(self, prompt):
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 500:
            raise ValueError("자연어 요청을 1~500자로 입력해 주세요.")
        _validate_topic(prompt)
        ctx = _request_context(prompt)
        if isinstance(ctx, SpeciesClarification):
            return ctx.reply(prompt.strip())
        interest_command = ctx.target_requested or ctx.stops_and_removes_interest
        if (not interest_command and re.search(_TARGET_TERM, ctx.text)
                and re.search(r"추가|등록|지정|지워|빼|삭제|제거|제외", ctx.text)):
            raise ValueError("YOLO 클래스명과 조사 대상종 추가 또는 제거 요청을 함께 입력해 주세요.")
        if (not interest_command and ctx.tracking_requested and ctx.tracking_enabled is None
                and not (ctx.observation_requested or ctx.alert_requested)):
            raise ValueError(_TRACKING_REQUEST_HELP)
        if interest_command:
            if ctx.interest_removals:
                change_interest = self.update_interest_species
            elif ctx.remove_interest or ctx.stops_and_removes_interest:
                change_interest = self.remove_interest_species
            else:
                change_interest = self.set_target
            if change_interest is None:
                raise AgentUnavailable("조사 대상종 목록을 변경할 수 없어요.")
        if not self.single_request.acquire(blocking=False):
            raise AgentUnavailable("이전 에이전트 요청을 처리하고 있어요.")
        try:
            return self._run_model(prompt, ctx) if self.llama_url else self._run_demo(ctx)
        finally:
            self.single_request.release()

    def _select(self, messages, schemas, *, tool_choice="auto"):
        payload = {"model": "qwen", "messages": messages, "tools": schemas, "parallel_tool_calls": False,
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
        if ctx.stops_and_removes_interest:
            if name != "stop_tracking_and_remove_interest" or args != {"species": ctx.species}:
                raise ValueError("추적 중단과 조사 대상종 제거에 지정한 종을 확인해 주세요.")
            return
        if ctx.interest_removals:
            expected = {"add": ctx.interest_species, "remove": ctx.interest_removals}
            if name != ctx.target_tool or args.keys() != expected.keys() or any(
                    not isinstance(args[key], list) or len(args[key]) != len(names)
                    or any(not isinstance(item, str) for item in args[key])
                    or set(args[key]) != set(names) for key, names in expected.items()):
                raise ValueError("추가할 종과 뺄 종이 입력한 내용과 같은지 확인해 주세요.")
            return
        if ctx.target_requested:
            names = args.get("species")
            if (name != ctx.target_tool or set(args) != {"species"}
                    or (name == "set_target" and names != ctx.species)
                    or (name != "set_target" and (
                        not isinstance(names, list) or len(names) != len(ctx.interest_species)
                        or any(not isinstance(item, str) for item in names)
                        or set(names) != set(ctx.interest_species)))):
                raise ValueError("조사 대상종 함수나 클래스가 요청과 달라 실행하지 않았어요.")
            return
        allowed = {"get_daily_summary", "set_tracking", "set_alert"}
        if name not in allowed or args.get("species") != ctx.species:
            raise ValueError("함수 또는 동물이 요청과 달라 실행하지 않았어요.")
        if name == "get_daily_summary":
            if set(args) != {"date", "species"} or args["date"] not in (ctx.day_argument, ctx.day.isoformat()):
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
            elif name == "update_interest_species":
                added, removed = self.update_interest_species(ctx.interest_species, ctx.interest_removals)
                result = {"added": list(added), "removed": list(removed)}
            elif name == "remove_interest_species":
                removed = self.remove_interest_species(ctx.interest_species)
                result = {"species": list(ctx.interest_species), "removed": list(removed)}
            elif name == "stop_tracking_and_remove_interest":
                removed = self.remove_interest_species((ctx.species,), stop_tracking=True)
                result = {"species": ctx.species, "removed": bool(removed)}
            else:
                apply = self.set_tracking if name == "set_tracking" else self.store.set_alert
                apply(ctx.species, args["enabled"])
                result = dict(args)
        except (OSError, DatabaseError, RuntimeError, ValueError) as error:
            raise AgentUnavailable(f"관측 시스템이 {name} 실행에 실패했어요. {error}") from error
        calls.append({"name": name, "arguments": args, "result": result})
        return result

    def _run_model(self, prompt, ctx):
        schemas = _schemas(ctx)
        offered = {tool["function"]["name"] for tool in schemas}
        conditional = ctx.alert_requested and ctx.prior_observation
        system = "요청에 맞는 함수 하나만 호출한다."
        if conditional:
            ctx.validate_switch("set_alert", True)
            system += " 조건부 표시는 출현 기록부터 조회한다."
        elif len(schemas) > 1:
            system += " 모호하면 호출하지 않는다."
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        calls = []
        explicit_control = (ctx.target_requested or ctx.stops_and_removes_interest
                            or ctx.tracking_enabled is not None or ctx.direct_alert())
        explicit_summary = offered == {"get_daily_summary"} and ctx.observation_requested
        choice = "required" if explicit_control or explicit_summary else "auto"
        first, name, args = self._select(messages, schemas, tool_choice=choice)
        if not conditional:
            if name not in offered:
                raise ValueError("요청에 제공된 함수가 아니어서 실행하지 않았어요.")
            self._execute(ctx, calls, name, args)
            return self._reply(calls, "qwen")
        if name not in {"get_daily_summary", "set_alert"}:
            raise ValueError("조건부 출현 표시를 위한 함수가 선택되지 않았어요.")
        if name == "set_alert":
            self._check_args(ctx, name, args)
        # When the model proposes a premature write, resolve the prerequisite in SQLite first.
        lookup_args = args if name == "get_daily_summary" else {"date": ctx.day.isoformat(), "species": ctx.species}
        record = self._execute(ctx, calls, "get_daily_summary", lookup_args)
        if record["count"] == 0:
            return self._reply(calls, "qwen")
        # The read's arguments already identify the day and species. Its count decides the second call.
        feedback = {"count": record["count"]} if name == "get_daily_summary" else {
            "applied": False, "verified_observation": {
                "date": record["date"], "species": record["species"], "count": record["count"],
            },
        }
        messages[0] = {"role": "system", "content": "실제 관측이 확인됐다. 해당 종의 대시보드 출현 표시를 켠다."}
        messages.append({"role": "assistant", "content": "", "tool_calls": [first]})
        messages.append({"role": "tool", "tool_call_id": first["id"], "content": json.dumps(feedback, ensure_ascii=False)})
        alert = _tool("set_alert", "확인된 종의 대시보드 출현 표시를 켠다.",
                      {"species": {"type": "string", "enum": [ctx.species]},
                       "enabled": {"type": "boolean", "enum": [True]}})
        _, name, args = self._select(messages, [alert], tool_choice="required")
        if name != "set_alert" or args.get("enabled") is not True:
            raise ValueError("관측 조건은 충족했지만 올바른 출현 표시 설정이 선택되지 않았어요.")
        self._execute(ctx, calls, name, args)
        return self._reply(calls, "qwen")

    def _run_demo(self, ctx):
        calls = []
        if ctx.stops_and_removes_interest:
            self._execute(ctx, calls, "stop_tracking_and_remove_interest", {"species": ctx.species})
            return self._reply(calls, "demo")
        if ctx.interest_removals:
            self._execute(ctx, calls, ctx.target_tool,
                          {"add": list(ctx.interest_species), "remove": list(ctx.interest_removals)})
            return self._reply(calls, "demo")
        if ctx.target_requested:
            species = ctx.species if ctx.target_tool == "set_target" else list(ctx.interest_species)
            self._execute(ctx, calls, ctx.target_tool, {"species": species})
            return self._reply(calls, "demo")
        if ctx.alert_requested:
            action = "set_alert"
        elif ctx.tracking_requested:
            action = "set_tracking"
        else:
            action = "get_daily_summary"
        conditional = ctx.alert_requested and ctx.prior_observation
        if conditional or action == "get_daily_summary":
            args = {"date": ctx.day.isoformat(), "species": ctx.species}
            result = self._execute(ctx, calls, "get_daily_summary", args)
            if action == "get_daily_summary" or not result["count"]:
                return self._reply(calls, "demo")
        enabled = (ctx.tracking_enabled if action == "set_tracking"
                   else not bool(re.search(r"꺼|끄|해제|중지|중단|비활성", ctx.text)))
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
            if name == "update_interest_species":
                for key, verb in (("removed", "조사 대상종에서 뺐어요"), ("added", "조사 대상종에 추가했어요")):
                    if result[key]:
                        labels = ", ".join(species_label(item) for item in result[key])
                        statements.append(f"{labels}을 {verb}.")
                if not (result["added"] or result["removed"]):
                    statements.append("조사 대상종 목록이 이미 요청하신 상태예요.")
                continue
            species = result["species"]
            if name == "add_interest_species":
                labels = ", ".join(species_label(species_name) for species_name in species)
                statements.append(f"조사 대상종 목록에 추가했어요. {labels}")
                continue
            if name == "remove_interest_species":
                removed = result["removed"]
                if removed:
                    labels = ", ".join(species_label(species_name) for species_name in removed)
                    statements.append(f"조사 대상종 목록에서 뺐어요. {labels}")
                missing = [species_label(species_name) for species_name in species if species_name not in removed]
                if missing:
                    statements.append(f"등록된 조사 대상종이 아니에요. {', '.join(missing)}")
                continue
            subject = species_label(species) if species in SPECIES else "모든 동물"
            if name == "get_daily_summary":
                statements.append(f'{result["date"]} {subject} 관측 {result["count"]}회.')
                if result["last_seen_at"]:
                    last = result["last_seen_at"]
                    local_time = datetime.fromisoformat(last).astimezone(KST).strftime("%H:%M:%S")
                    statements.append(f"마지막 관측 {local_time} KST.")
            elif name == "set_target":
                statements.append(f"{subject}을 조사 대상종으로 등록했어요.")
            elif name == "set_tracking" and result["enabled"]:
                statements.append(f"{subject}을 조사 대상종에 포함해 자동 추적을 켰어요.")
            elif name == "stop_tracking_and_remove_interest":
                if result["removed"]:
                    statements.append(f"자동 추적을 멈추고 조사 대상종에서 {subject}을 뺐어요.")
                else:
                    statements.append(f"자동 추적을 멈췄어요. 조사 대상종에 {subject}이 없어요.")
            else:
                action = "자동 추적을" if name == "set_tracking" else "출현 표시를"
                state = "켰어요" if result["enabled"] else "껐어요"
                statements.append(f"{subject} {action} {state}.")
        return {"answer": " ".join(dict.fromkeys(statements)), "calls": calls, "provider": provider}
