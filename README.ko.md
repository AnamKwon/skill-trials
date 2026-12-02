# Skill Trials

[English](README.md)

회의 메모, 주문 내역, 확정된 일정을 Codex나 Claude Code에 건네면 팀에 공유하거나 앱에 가져올 파일을 만들어 줍니다.

| 이렇게 요청하세요 | 받는 파일 | 완성 예시 |
|---|---|---|
| “이 회의록으로 할 일 표를 만들어 줘. 담당자와 기한 옆에 근거 발언도 붙여 줘.” | Markdown과 CSV. 정하지 않은 담당자·기한은 미정으로 남깁니다. | [회의 할 일 표](examples/work/action-list.md) · [CSV](examples/work/action-list.csv) |
| “어제와 오늘의 주문 내역을 주문번호 기준으로 비교해서 달라진 행만 뽑아 줘.” | 추가·삭제·변경된 주문과 전후 값이 담긴 CSV | [주문 변경 내역](examples/work/order-changes.csv) |
| “서울 시간으로 잡힌 회의와 종일 출시 일정을 캘린더에 넣을 파일로 만들어 줘.” | 캘린더 앱에서 가져올 수 있는 ICS 파일 | [팀 캘린더](examples/work/team-calendar.ics) |

## 설치하고 첫 파일 만들기

Python 3.11 이상 가상환경에서 실행하세요.

```sh
python -m pip install https://github.com/AnamKwon/skill-trials/releases/download/v0.3.0/skill_trials-0.3.0-py3-none-any.whl
skill-trials export ./trial-marketplace
cd ./trial-marketplace
skill-trials reconcile examples/work/orders-before.csv examples/work/orders-after.csv --key 주문번호 -o changes.csv
```

예제에서는 주문 3건의 차이가 `changes.csv`에 저장됩니다. 실제로 쓸 때는 두 CSV 경로와 키 열 이름을 바꾸세요. [릴리스 파일과 체크섬](https://github.com/AnamKwon/skill-trials/releases/tag/v0.3.0)

## 호스트에 연결

wheel 설치 후 호스트의 PATH에서 `skill-trials` 명령을 찾을 수 있게 하세요. Codex에서는 공개 태그를 지정해 설치합니다.

```sh
codex plugin marketplace add https://github.com/AnamKwon/skill-trials.git --ref v0.3.0
codex plugin add skill-trials@skill-trials-local
```

Claude Code에서는 GitHub 마켓을 등록하고 플러그인을 설치합니다.

```sh
claude plugin marketplace add https://github.com/AnamKwon/skill-trials.git
claude plugin install skill-trials@skill-trials-local
```

## 명령줄에서 파일 만들기

내보낸 마켓플레이스 또는 소스 디렉터리에서 실행합니다.

```sh
skill-trials action-tracker examples/work/meeting.md examples/work/actions.json --language ko --format markdown -o tasks.md
skill-trials action-tracker examples/work/meeting.md examples/work/actions.json --language ko --format csv -o tasks.csv
skill-trials calendar examples/work/schedule.json -o launch.ics
```

회의 스킬은 원문을 읽고 후속 업무를 추출합니다. CLI는 추출된 JSON을 입력받아 근거 인용이 원문에 있는지 확인하고 새 파일에 저장합니다. 일정 스킬은 필요한 시간대를 확인해 ICS 파일을 만들며 가져오기는 사용자가 선택합니다.

다른 MCP 클라이언트에서도 로컬 stdio 서버 명령을 `skill-trials`, 인수를 `serve`로 지정하면 됩니다. 회의록은 `build_action_tracker`, 주문 비교는 `reconcile_csv_exports`, 캘린더 생성은 `build_calendar_file`을 사용합니다.

<details>
<summary>MCP 서버·훅·플러그인 설치를 검증하는 개발 도구</summary>

## 검증 예제 실행

Python 3.11 이상이 필요합니다. 아래 예시는 Python 3.12와 POSIX 셸 기준입니다. 먼저 가상환경을 만드세요.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
```

**wheel 파일을 받았다면** 해당 파일이 있는 디렉터리에서 설치한 뒤 예제를 꺼내세요.

```sh
python -m pip install ./skill_trials-0.3.0-py3-none-any.whl
skill-trials export ./trial-marketplace
cd ./trial-marketplace
```

**소스 ZIP을 받았다면** 압축을 풀고 `pyproject.toml`이 있는 `skill-trials` 디렉터리로 이동해 설치하세요.

```sh
python -m pip install .
```

이제 `examples`가 있는 현재 디렉터리에서 실행하세요.

```sh
skill-trials demo
skill-trials run examples/plan.json -- skill-trials serve
```

첫 명령은 한글 필드 안에 줄바꿈이 들어간 주문 2건을 두 버전의 실제 MCP 서버에 보냅니다. 첫 버전이 3행이라고 잘못 보고하고 수정 버전이 2행을 반환하는지 검증합니다. 다음 샘플은 잘못된 계획을 거절하는지 확인한 다음, 같은 연결에서 정상 계획의 검사 수와 도구 이름을 검증합니다. 반환된 `cases` 두 항목이 모두 `pass`이면 성공입니다.

| 확인할 사항 | 명령 |
|---|---|
| 반환값과 기대값이 어디서 달라지는가 | `skill-trials run plan.json --explain -- 내서버` |
| 잘못 쓴 인수가 부작용을 일으키는가 | `skill-trials run plan.json --named-arguments -- 내서버` |
| 동일 입력으로 변경 전후 결과가 달라졌는가 | `skill-trials compare before.json after.json` |
| 파일 내용이 두 실행에서 같은가 | 각 실행에 `--fixture input=파일경로` 추가 |
| 의도한 버전의 스크립트가 실행되는가 | `python server.py`에서 `server.py`를 확인하려면 `--expect-arg-sha256 "1=$RELEASE_SCRIPT_SHA256"` 추가 |
| 배포 폴더의 참조가 이동 후에도 유효한가 | `skill-trials inspect plugin` |
| GUI 호스트의 PATH에서 실행 파일을 찾는가 | `skill-trials doctor skill-trials --path "호스트의 PATH"` |
| 이벤트 훅이 올바른 결정을 내리고 상태를 보존하는가 | `skill-trials hook examples/hook-plan.json -- python "$PWD/examples/review_hook.py"` |

같은 이벤트 계획을 수정 전후의 훅에서 실행하면 `skill-trials compare before.json after.json`으로 어떤 이벤트가 고쳐졌는지 확인할 수 있습니다. MCP에서만 작업하는 경우에는 두 영수증을 `compare_trial_receipts`에 전달합니다.

`RELEASE_SCRIPT_SHA256`에는 확인할 릴리스에서 별도로 확보한 파일 해시를 넣습니다. 서버 명령의 첫 단어가 0번이며 이후 인수는 1번부터 셉니다. 실제 전달할 파일이 다르면 서버 기동 전에 거절합니다. 전후 두 파일이 각 릴리스 해시와 일치하면 같은 플랜으로 버전을 비교할 수 있습니다.

`--explain`의 영수증에는 실패한 검사 값이 일부 포함됩니다. 기본 영수증은 사례 ID와 실패 코드만으로 문제를 표시합니다.

별 1만 개 초과가 조건이라면 `{"pointer":"/stars","range":{"min":10001}}`로 검사할 수 있습니다. 이미지 품질 점수가 0.95 이상이어야 한다면 `{"pointer":"/overall/silhouette_iou","range":{"min":0.95,"max":1}}`을 씁니다. 경곗값은 포함됩니다. 주문 수처럼 정확한 값이 정해진 조건에는 `equals`를 사용합니다.

## 기존 스킬을 평가하는 보조 도구

[인기 스킬 평가 스킬](plugin/skills/evaluate-popular-skill/SKILL.md)은 호스트의 웹 검색 또는 연결된 카탈로그로 후보를 찾고, 고정된 커밋의 문서와 실제 과제 결과를 확인합니다. 예를 들어 “별 1만 개를 넘긴 저장소에서 한국어 CSV의 줄 번호 오류를 검수할 스킬을 찾아, 짧은 예제로 확인해 줘”라고 요청하세요.

별도로 설치한 `practical-checks` MCP가 있다면 다음 예제로 검색과 문서 점검을 한 번에 검증할 수 있습니다.

```sh
skill-trials run examples/popular-skill.json --named-arguments -- practical-checks
```

첫 사례는 날짜가 기록된 로컬 카탈로그에서 별이 1만 개를 넘는 `obra/superpowers`의 완료 검증 스킬을 찾고 저장소 스타 출처를 확인합니다. 다음 사례는 같은 ID의 스킬 문서에서 선언된 이름과 점검 상태를 읽습니다. 후보를 탐색할 때는 LLM에 “리뷰와 관련된 스킬 중 별 1만 개를 넘긴 저장소를 찾고 조회일과 원문을 보여 줘”라고 요청하세요. 실시간 순위가 필요할 때는 먼저 검색 서버의 카탈로그를 갱신합니다.

## Excel 수식과 저장된 합계 확인

별도 Excel 예제를 쓰려면 패키지 설치 단계에서 소스는 `python -m pip install '.[workbook]'`, wheel은 `python -m pip install './skill_trials-0.3.0-py3-none-any.whl[workbook]'`로 선택 의존성을 설치하세요. `examples`가 있는 디렉터리에서 같은 계획으로 두 파일을 비교할 수 있습니다.

```sh
skill-trials run examples/workbook-plan.json -- python examples/workbook_server.py examples/tickets-no-cache.xlsx
skill-trials run examples/workbook-plan.json -- python examples/workbook_server.py examples/tickets-with-cache.xlsx
```

두 파일의 `Tickets!B5`는 모두 `=SUM(B2:B4)`입니다. 첫 파일은 합계가 저장돼 있지 않아 종료 코드 1, 두 번째는 저장된 합계가 13이어서 0을 반환합니다. 이 예제는 재계산 없이 읽는 프로그램이 받는 값을 확인합니다. 실제 Excel이 파일을 열 때 보여 주는 화면은 별도 관찰이 필요합니다.

## 설치할 플러그인 꺼내기

wheel에는 두 호스트용 마켓플레이스, 스킬, 예제와 한국어 설명서가 들어 있습니다. 위에서 내보낸 디렉터리 또는 소스 ZIP의 프로젝트 디렉터리를 마켓플레이스로 등록하세요. MCP 실행 파일이 호스트의 PATH에 있어야 합니다. [호스트별 설치와 JSON 형식](README.md)

로컬 마켓플레이스 폴더를 옮긴 뒤에는 새 경로를 다시 등록하세요. 이 프로젝트의 macOS 실험에서 Codex 0.172.0은 옛 캐시를 계속 사용했고, Claude Code 2.1.331은 설치 상태가 활성으로 표시되는 동안 MCP 연결을 잃었습니다. 새 경로에서 Codex의 `plugin add` 또는 Claude의 `plugin update`를 실행한 뒤 새 호스트에서 해당 버전에만 있는 스킬과 도구를 확인했습니다.

## MCP만 사용할 수 있는 LLM

호스트에서 `skill-trials serve --registry examples/registry.json`을 실행하도록 설정하면, LLM은 등록된 이름으로 플러그인 검사를 요청하거나 실제 계획을 재생할 수 있습니다. 예제의 `inspect_registered_bundle({"label":"release"})`는 배포 파일을 확인하고, `run_registered_trial({"label":"sample"})`은 두 사례의 실제 MCP 호출을 실행합니다. 실행 파일, 인수와 입력 계획은 호스트가 지정합니다.

다른 작업 디렉터리에서 시작하는 GUI 호스트에는 `registry.json`의 절대 경로를 지정하세요. 예제를 내보낸 디렉터리에서 `skill-trials run examples/agent-session.json -- skill-trials serve --registry "$PWD/examples/registry.json"`을 실행하면 등록된 훅까지 포함한 네 사례를 바로 확인할 수 있습니다.

`run_registered_hook({"label":"review"})`는 등록된 Python 훅에 세 이벤트를 보내고 반환값과 파일 상태를 확인합니다. Bash 훅을 등록할 때는 `"interpreter":"bash"`를 지정합니다. 서버는 등록 시의 계획과 스크립트 내용을 호출 전에 다시 확인합니다. 등록용 스크립트는 임시 디렉터리에 복사되므로 스크립트 옆의 파일을 읽는 훅은 로컬 CLI에서 전체 패키지로 실행하세요.

Python MCP 서버 자체에 오타 거절을 적용할 때는 SDK 2.0.0의 `MCPServer` 대신 `skill_trials.strict.NamedArgumentsMCPServer`를 사용할 수 있습니다. 일반 MCP 클라이언트에서도 잘못된 최상위 인수 이름을 도구 함수 실행 전에 거절합니다. [검증 데이터](docs/evidence.md)

Codex와 Claude Code가 같은 컴퓨터에서 상태를 쓰는 작업을 공유한다면, POSIX에서는 두 등록 설정이 같은 `lock_file`을 가리키게 할 수 있습니다. 같은 작업의 동시 실행을 거절하고 첫 작업이 끝난 뒤 다른 호스트에서 재시도할 수 있습니다.

## Linux 컨테이너에서 훅 실행하기

컨테이너에서 자식 프로세스를 만드는 훅을 실행한다면 종료된 고아 프로세스를 회수하는 init을 함께 사용하세요. Docker에서는 `docker run`에 `--init`을 추가하고, Compose에서는 해당 서비스에 `init: true`를 설정합니다. Linux arm64 실험에서 회수 기능이 없는 Python이 PID 1일 때 훅 시간 초과와 취소 후 좀비 프로세스 두 개가 남았습니다. 같은 입력에 Docker init을 사용하자 정리 검사까지 통과했습니다.

</details>
