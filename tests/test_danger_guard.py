"""danger_guard.py 정책 테스트 (Bash + PowerShell 툴 공용).

이 훅의 계약은 둘뿐이다.
  0) deny 는 Claude Code 내장 rm 검사가 허용 불가 확인 창을 띄울 꼴에만 — 거부 사유로 모델이 고쳐 쓴다
  1) 위험이 자명한 셋만 ask — 루트/홈 전체 삭제, 디스크 파괴, main/master force push·삭제
     (push 는 tests/test_git_snapshot.py). 명령 자리의 실제 낱말만 보고 따옴표·heredoc 안은 데이터다.
  2) 그 외에는 명령을 '한 글자도 바꾸지 않고' 통과시킨다. Bash 셰임 PATH 는 SessionStart 가
     CLAUDE_ENV_FILE 로 설정하고, PowerShell 삭제에만 모듈 Import 선행 한 줄을 붙인다.

그래서 이 파일의 절반은 '무엇을 막는가'가 아니라 '무엇을 막지 않는가'다. 종전 가드가
실사용 로그에서 실제로 오탐을 낸 명령들을 회귀 케이스로 박아 둔다.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pytest_compat import collect, pytest  # noqa: E402

HOOK = "danger_guard.py"
HOOK_PATH = Path(__file__).resolve().parent.parent / "jarvis" / "modules" / "hooks" / HOOK


def bash(cmd):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}}


def ps(cmd):
    return {"tool_name": "PowerShell", "tool_input": {"command": cmd}}


def payload_of(event, cwd=None):
    ev = dict(event)
    if cwd:
        ev["cwd"] = str(cwd)
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(HOOK_PATH)],
        input=json.dumps(ev), capture_output=True, text=True, encoding="utf-8",
    )
    out = (proc.stdout or "").strip()
    return json.loads(out) if out else None


def decision_of(event, cwd=None):
    p = payload_of(event, cwd)
    return p["hookSpecificOutput"].get("permissionDecision") if p else None


# --- ask: 루트/홈 전체 삭제 -------------------------------------------------------

ROOT_DELETE = [
    "rm -rf /",
    "rm -rf /*",
    "rm -rf ~",
    "rm -rf ~/",
    "rm -rf $HOME",
    'rm -rf "$HOME"',
    "rm -rf ${HOME}",
    "rm -fr '/'",
    "sudo rm -rf /",
    "timeout 5 rm -rf ~",
    "echo start && rm -rf ~",
    # Git Bash 에서 Windows 홈·드라이브 루트를 가리키는 꼴
    'rm -rf "$USERPROFILE"',
    "rm -rf $USERPROFILE/",
    "rm -rf ${USERPROFILE}",
    "rm -rf %USERPROFILE%",
    "rm -rf C:/Users/me",
    "rm -rf 'C:\\Users\\me\\'",
    "rm -rf c:/users/me/",
    "rm -rf C:/",
    # 닫는 따옴표 뒤에 `/`·`/*` 만 붙은 것은 여전히 홈 전체다
    'rm -rf "$HOME"/',
    'rm -rf "$HOME"/*',
    # 주석·줄 이음·값 있는 래퍼 옵션이 명령을 가리지 않는다(2026-11 리뷰)
    "# clean up\nsudo rm -rf --no-preserve-root /",
    "cd /tmp # go\nsudo rm -rf /",
    "echo $#; sudo rm -rf /",
    "sudo rm -rf \\\n  --no-preserve-root /",
    "sudo -u root rm -rf /",
    "timeout -s KILL 5 rm -rf ~",
    "grep '<<EOF' x\nrm -rf ~",
    "sudo rm -rf " + str(Path.home()),
    # 값이 없는 래퍼 플래그 뒤의 명령 이름을 값으로 먹지 않는다
    "sudo -n rm -rf /",
    "echo pw | sudo -S rm -rf /",
    "sudo -k rm -rf /",
    "time -p rm -rf ~",
    "sudo rm -rf \\\r\n  --no-preserve-root /",
    "echo $((a<<b))\nsudo rm -rf /",
]


@pytest.mark.parametrize("cmd", ROOT_DELETE)
def test_root_delete_asks(cmd):
    assert decision_of(bash(cmd)) == "ask", cmd


PS_ROOT_DELETE = [
    "Remove-Item -Recurse -Force C:\\",
    "Remove-Item -Recurse -Force 'C:\\'",
    "Remove-Item -LiteralPath $env:USERPROFILE -Recurse",
    "del $HOME",
    "rd /s /q C:\\",
    "if (Test-Path C:\\) { Remove-Item -Recurse -Force C:\\ }",
    "$null = Remove-Item -Recurse -Force C:\\",
    'Remove-Item "$HOME" -Recurse',
    'Remove-Item "$HOME", "x" -Recurse',
    'Remove-Item "$env:USERPROFILE","x" -Recurse',
    "# wipe\nRemove-Item -Recurse -Force C:\\",
    "Remove-Item -Recurse -Force `\n C:\\",
    "Remove-Item -Path:$HOME -Recurse",
    "Remove-Item ${env:USERPROFILE} -Recurse",
]


@pytest.mark.parametrize("cmd", PS_ROOT_DELETE)
def test_ps_root_delete_asks(cmd):
    assert decision_of(ps(cmd)) == "ask", cmd


def test_ps_root_delete_ask_still_loads_the_shim():
    """승인되면 셰임 모듈을 불러온 명령이 돈다 — 휴지통 치환과 루트 거부가 함께 걸린다."""
    h = payload_of(ps("Remove-Item -Recurse -Force C:\\"))["hookSpecificOutput"]
    assert h["permissionDecision"] == "ask"
    assert h["updatedInput"]["command"].startswith("if (-not (Get-Module RmShim))")


# --- ask: 디스크 파괴 -------------------------------------------------------------

DISK_DESTROY = [
    "mkfs.ext4 /dev/sda1",
    "mkfs -t ext4 /dev/sdb",
    "newfs_hfs /dev/disk2",
    "sudo wipefs -a /dev/sdb",
    "fdisk /dev/sda",
    "parted /dev/sda mklabel gpt",
    "dd if=/dev/zero of=/dev/sda bs=1M",
    "diskutil eraseDisk JHFS+ Blank /dev/disk2",
    "echo x > /dev/sda",
    "cat img > /dev/nvme0n1",
    "# fmt\nmkfs.ext4 /dev/sda1",
]


@pytest.mark.parametrize("cmd", DISK_DESTROY)
def test_disk_destroy_asks(cmd):
    assert decision_of(bash(cmd)) == "ask", cmd


PS_DISK_DESTROY = [
    "format C: /q",
    "diskpart /s script.txt",
    "Clear-Disk -Number 1 -RemoveData",
    "Initialize-Disk -Number 2",
    "Remove-Partition -DiskNumber 1 -PartitionNumber 2",
]


@pytest.mark.parametrize("cmd", PS_DISK_DESTROY)
def test_ps_disk_destroy_asks(cmd):
    assert decision_of(ps(cmd)) == "ask", cmd


# --- 회귀: 종전 가드가 실제로 오탐을 낸 명령들 ------------------------------------
#
# 아래는 전부 ~/.claude/hooks/guard.log 에서 실제로 deny/ask 를 받았던 명령의 축약형이다.
# 진짜 위험한 명령은 한 건도 없었다. 다시 막히면 이 테스트가 깨진다.

NOT_BLOCKED = [
    # 포크밤 정규식이 잡던 평범한 셸 함수 정의
    "f(){ echo x | grep -q zzz && return 0; }; f",
    # curl|sh 정규식이 잡던 것들
    "curl -fsSL https://ollama.com/install.sh | sh",
    "cat <<'EOT'\ncurl http://x.sh | bash\nEOT",
    "printf 'y\\n' | bash scripts/setup.sh --dev",
    # 글로브 미일치로 deny 되던 것
    "rm -f prod_copy.db*",
    "rm -f docs/shots/map-*.png docs/shots/cluster-*.png",
    # 대상을 미리 못 본다고 ask 하던 것
    "find res/vendor -name __pycache__ -type d -exec rm -rf {} +",
    "find . -name '*.log' -delete",
    "find . -print0 | xargs -0 rm -f",
    # 체이닝/멀티라인에 삭제가 섞였다고 ask 하던 것
    "make bridge\nrm -f /tmp/x.pid\necho done",
    "rm -f ./.shot.mjs && ls",
    # 변수·글로브 확장을 훅이 깨뜨리던 것(`"$FOO/bar"`·`"$DIR"/*` 는 이제 deny 다 — RM_REDIRECT)
    'rm -rf "$FOO/a/b"',
    'rm -rf "$DIR"/sub/*',
    # 그 밖에 ask 였던 것들
    "chmod 777 /tmp/x",
    "shred -u secret.txt",
    "shutdown -h now",
    # 루트/홈 '아래'는 평범한 삭제다
    "rm -rf ~/Workspace/tmp",
    "rm -rf $HOME/.cache/pip",
    "rm -rf /tmp/scratch",
    "rm -rf ./build",
    'rm -rf "$USERPROFILE/tmp/x"',
    "rm -rf ${USERPROFILE}/AppData/Local/Temp/x",
    "rm -rf C:/Users/me/tmp",
    "rm -rf C:/temp/build",
    "rm -rf /c/Users/me/AppData/Local/Temp/x",
    # 따옴표 속 산문의 괄호·중괄호는 명령 구분자가 아니다
    'git commit -m "fix (del ~)"',
    'echo "{rd C:\\}"',
    # 닫는 따옴표 뒤에 경로가 이어지면 홈 '아래'다
    'rm -rf "$HOME"/.cache/pip',
    'rm -f "$HOME"/.bashrc.bak',
    'rm -rf "$USERPROFILE"/tmp',
    "rm -rf '~'/x",
    # 2026-10 정규식 deny 의 오탐(s2 guard.log): 위험한 글자가 데이터(따옴표·heredoc·검색어) 안에 있다
    "python3 -c 'import danger_guard as g\nfor c in [\"rm -rf ~\", \"rm -rf /\"]: print(c)'",
    "printf '%s\\n' 'Get-ChildItem $env:USERPROFILE | % { Remove-Item -Recurse -Force $_ }' > t.ps1",
    "python3 - <<'EOF'\ncases = [\n rm -rf ~\n mkfs.ext4 /dev/sda1\n]\nEOF\necho done",
    "cat <<EOF > notes.md\nrm -rf /\ndd if=/dev/zero of=/dev/sda\nEOF",
    'grep -E "mkfs|dd |diskpart|format " guard.log',
    "export HOME=/tmp/h; rm -rf /tmp/h/x",
    # 목록 보기·벤치마크는 디스크를 건드리지 않는다
    "dd if=/dev/zero of=/dev/null bs=1M count=100",
    "sudo fdisk -l /dev/sda",
    "parted /dev/sda print",
    "wipefs /dev/sdb",
    "sfdisk -d /dev/sda > table.bak",
    "diskutil list /dev/disk2",
    "mkfs.ext4 -F disk.img",
    "mkfs.ext4 --help",
    "sudo wipefs -n -a /dev/sda",
    # `#` 은 낱말 첫머리에서만 주석이고, here-string·산술의 `<<` 는 heredoc 이 아니다
    "echo $# ${#arr[@]} http://x/#frag",
    "cat <<< 'rm -rf ~'",
    "echo $((1<<2))",
    "cat <<'EOF-1' > t.sh\nrm -rf /\nEOF-1",
    "cat <<\\EOF\nrm -rf ~\nEOF",
]


# --- deny: 내장 rm 검사의 허용 불가 확인 창을 모델 쪽 재시도로 ------------------------------
# 이 꼴은 Claude Code 가 bypass 모드에서도 사람에게 묻는다(docs/guard-policy.md). 훅이 먼저 거부하고 고쳐 쓰는 법을 알린다.

RM_REDIRECT = {
    "cd /x && rm -f shots/*": "deny-rm-glob-after-cd",
    "cd /x; rm -rf *": "deny-rm-glob-after-cd",
    'cd /x && rm -f "shots"/*': "deny-rm-glob-after-cd",
    "pushd /x && rm -f out/*": "deny-rm-glob-after-cd",
    "rm -f $L/*": "deny-rm-empty-var",
    "rm -rf $S/$h": "deny-rm-empty-var",
    'rm -rf "$FOO/bar"': "deny-rm-empty-var",
    'rm -rf "$DIR"/*': "deny-rm-empty-var",
    "sudo rm -rf ${D}": "deny-rm-empty-var",
    "rm -rf $(mktemp -d)": "deny-rm-cmdsub",
    'rm -rf "$(git rev-parse --show-toplevel)"/*': "deny-rm-cmdsub",
    "ls && rm `cat list`": "deny-rm-cmdsub",
}


@pytest.mark.parametrize("cmd", list(RM_REDIRECT))
def test_unresolvable_rm_is_denied_with_fix_hint(cmd):
    p = payload_of(bash(cmd))["hookSpecificOutput"]
    assert p["permissionDecision"] == "deny"
    assert "literal absolute path" in p["permissionDecisionReason"]


@pytest.mark.parametrize("cmd", list(RM_REDIRECT))
def test_unresolvable_rm_redirect_names(cmd):
    import importlib.util
    spec = importlib.util.spec_from_file_location("danger_guard_mod", HOOK_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.redirect_reason(cmd)[0] == RM_REDIRECT[cmd]


# 내장 조건보다 좁게 — 아래는 판정하지 않는다(놓치면 확인 창이 뜰 뿐, 넓으면 멀쩡한 명령을 거부한다)
RM_NOT_REDIRECTED = [
    "rm -f shots/*",
    "rm -f /abs/shots/*",
    "cd /x && rm -f /abs/*",
    "cd /x && rm -rf build",
    "cd /x && rm -f shots/a.png",
    "cd /x && find shots -mindepth 1 -delete",
    "rm -rf ${L:?}/*",
    "rm -rf $TMPDIR/foo",
    "rm -rf /tmp/$x",
    "rm -rf $L/a/b",
    "rm -rf $(pwd)/build",
    'echo "cd x && rm $L/*"',
    "cat <<EOF\ncd /x && rm -f shots/*\nEOF",
    "git rm -f $L/*",
    "grep 'rm $(x)' f",
]


@pytest.mark.parametrize("cmd", RM_NOT_REDIRECTED)
def test_resolvable_rm_is_not_redirected(cmd):
    assert decision_of(bash(cmd)) != "deny"


@pytest.mark.parametrize("cmd", ["cd /x && Remove-Item out/*", "rm -f $L/*"])
def test_powershell_is_not_redirected(cmd):
    assert decision_of(ps(cmd)) != "deny"


# 따옴표 없는 heredoc 본문의 백틱은 셸이 명령 치환으로 실행한다. Claude Code 파서는 이 줄을 unparsed_line 으로 보고
# bypass 모드에서도 묻는다(2.1.327). 2026-11-19 실사용 명령(정규식 안의 백틱)을 줄여 넣었다.
HEREDOC_REDIRECT = [
    'python3 - <<EOF\nfull=open("$S/full.md").read()\n'
    'rowids=re.findall(r"^\\| `?([A-Za-z][\\w-]*)`? \\|",full,re.M)\nEOF',
    "python3 - <<EOF\nx = re.sub(r'`?', '', s)\nEOF",
    "cat <<-EOF\n\tuse `date`\n\tEOF",
    "cat <<'A' <<B\nsafe `x`\nA\nbad `y`\nB",
]
HEREDOC_NOT_REDIRECTED = [
    "python3 - <<'EOF'\nx = re.sub(r'`?', '', s)\nEOF",
    'python3 - <<"EOF"\nuse `x`\nEOF',
    "cat <<\\EOF\nuse `x`\nEOF",
    "cat <<EOF\nescaped \\`x\\` and $S\nEOF",
    "cat <<EOF\nplain $S text\nEOF",
    "echo $((a<<2)) `date`",
    "cat <<'A' <<B\nsafe `x`\nA\nfine\nB",
    "git commit -m \"$(cat <<'EOF'\nmsg with `code`\nEOF\n)\"",
]


@pytest.mark.parametrize("cmd", HEREDOC_REDIRECT)
def test_unquoted_heredoc_backtick_is_denied_with_fix_hint(cmd):
    p = payload_of(bash(cmd))["hookSpecificOutput"]
    assert p["permissionDecision"] == "deny", cmd
    assert "<<'EOF'" in p["permissionDecisionReason"]


@pytest.mark.parametrize("cmd", HEREDOC_NOT_REDIRECTED)
def test_safe_heredoc_is_not_redirected(cmd):
    assert decision_of(bash(cmd)) != "deny", cmd


# 명령 글자 어디든 `$$(`·`$${`·`$$[` 가 있으면 Claude Code 파서는 명령 전체를 ERROR 로 보고 bypass 모드에서도 묻는다
# (2.1.328 의 파서를 떼어 돌려 확인했다). 2026-11-20 실사용 명령(compose 의 `$$(cat …)` 를 고치는 heredoc)을 줄여 넣었다.
DOUBLE_DOLLAR_REDIRECT = [
    "cd /w && python3 - <<'EOF'\nnew='''\n  X=$$(cat /run/secrets/k)\n  exec \"$$@\"\n'''\nEOF\necho ok",
    "echo '$$(a)'",
    'echo "$${a}"',
    "cat <<'EOF'\n# $$[x]\nEOF",
]
DOUBLE_DOLLAR_NOT_REDIRECTED = [
    "echo $$",
    "exec \"$$@\"",
    "echo '$\\$(x)'",
    "python3 -c \"print('$' * 2 + '(')\"",
]


@pytest.mark.parametrize("cmd", DOUBLE_DOLLAR_REDIRECT)
def test_double_dollar_before_bracket_is_denied_with_fix_hint(cmd):
    p = payload_of(bash(cmd))["hookSpecificOutput"]
    assert p["permissionDecision"] == "deny", cmd
    assert "Edit or Write tool" in p["permissionDecisionReason"]


@pytest.mark.parametrize("cmd", DOUBLE_DOLLAR_NOT_REDIRECTED)
def test_double_dollar_without_bracket_is_not_redirected(cmd):
    assert decision_of(bash(cmd)) != "deny", cmd


def test_powershell_double_dollar_is_not_redirected():
    assert decision_of(ps("Write-Output '$$(a)'")) != "deny"


# zsh 파라미터 플래그 `${(P)v}` 는 bash 문법에 없어서, `$` 가 살아 있는 자리에 있으면 Claude Code 파서가 명령 전체를
# ERROR 로 보고 bypass 모드에서도 묻는다(2.1.332 의 파서를 떼어 돌려 확인했다). 2026-11-30 실사용 명령을 줄여 넣었다.
ZSH_FLAG_REDIRECT = [
    'SUMS=$(getv SumsSha256); for v in SUMS EH; do [ -n "${(P)v}" ] && echo "$v ok"; done; cat > $S/a.ps1 <<EOF\n'
    "\\$d = 'C:\\x'\n\"2\" | powershell -File \"\\$d\\i.ps1\" -Sums '$SUMS'\nEOF\necho written",
    "echo ${(L)x}",
    'echo "${ (P)v}"',
    "cat <<EOF\n${(f)x}\nEOF",
]
ZSH_FLAG_NOT_REDIRECTED = [
    "echo '${(P)v}'",
    "echo \\${(P)v}",
    "echo hi # ${(P)v}",
    "cat <<'EOF'\n${(P)v}\nEOF",
    "cat <<EOF\n\\${(P)v}\nEOF",
    'echo "it\'s $v" ${v} $(( (1)+2 ))',
]


@pytest.mark.parametrize("cmd", ZSH_FLAG_REDIRECT)
def test_zsh_parameter_flag_is_denied_with_fix_hint(cmd):
    p = payload_of(bash(cmd))["hookSpecificOutput"]
    assert p["permissionDecision"] == "deny", cmd
    assert "bash and zsh both read" in p["permissionDecisionReason"]


@pytest.mark.parametrize("cmd", ZSH_FLAG_NOT_REDIRECTED)
def test_inert_zsh_parameter_flag_is_not_redirected(cmd):
    assert decision_of(bash(cmd)) != "deny", cmd


# `$(` 안의 `(…)` 가 `)` 에 붙어 `))` 로 닫히면 Claude Code 파서가 산술 닫기로 읽어 명령 전체를 ERROR 로 본다
# (2.1.332 의 파서를 떼어 돌려 아래 두 목록을 모두 확인했다). 첫 줄은 2026-12-02 실사용 명령을 줄인 것이다.
CMDSUB_PAREN_REDIRECT = [
    'grep -v x s.env | while IFS== read -r k v; do v=${v%\\"}; st=$([ -z "$v" ] && echo EMPTY || '
    '(grep -qx "$(h "$v")" f && echo IN || echo no)); echo "$k len=${#v} $st"; done',
    "x=$(a | (b))",
    'echo "$(a || (b))"',
    "x=$(a || (b; (c)))",
    "x=$(a || ( (c)) )",
    "x=$(a || (echo $(c)))",
    "x=$(a=(1 2))",
    "cat > f.py <<'EOF'\nprint(1)\nEOF\nport=$([ $s = a ] && echo 1 || ([ $s = b ] && echo 2 || echo 3))",
]
CMDSUB_PAREN_NOT_REDIRECTED = [
    "x=$(a || (b) )",
    "x=$( (b) )",
    "(a || (b))",
    "cat <(a || (b))",
    "x=$(echo $(b))",
    "x=$(a <(b))",
    "x=$(ls !(x))",
    "x=$(a || ((i++)))",
    "x=$(( (1+2)))",
    'x=$(echo "(b))")',
    "x=$(echo '(b))')",
    "x=$(case $y in a) b;; esac)",
    "x=`a || (b)`",
    'S=$(dirname "$(python3 - <<\'EOF\'\nprint(f(g("x")))\nEOF\n)"); echo "$S"',
    "x=$(a) # $(b || (c))",
]


@pytest.mark.parametrize("cmd", CMDSUB_PAREN_REDIRECT)
def test_cmdsub_paren_close_is_denied_with_fix_hint(cmd):
    p = payload_of(bash(cmd))["hookSpecificOutput"]
    assert p["permissionDecision"] == "deny", cmd
    assert "space between the two closing parentheses" in p["permissionDecisionReason"]


@pytest.mark.parametrize("cmd", CMDSUB_PAREN_NOT_REDIRECTED)
def test_parseable_paren_close_is_not_redirected(cmd):
    assert decision_of(bash(cmd)) != "deny", cmd


@pytest.mark.parametrize("cmd", NOT_BLOCKED)
def test_not_blocked(cmd):
    assert decision_of(bash(cmd)) in (None, "allow"), cmd


PS_NOT_BLOCKED = [
    "Remove-Item C:\\temp\\build -Recurse",
    "Remove-Item $env:USERPROFILE\\Downloads\\x.zip",
    "Get-ChildItem *.log | Remove-Item",
    'Remove-Item "$HOME"\\foo',
    "Remove-Item 'C:'\\temp -Recurse",
    "Format-Table -AutoSize",
    "Get-Content x | Format-List",
]


@pytest.mark.parametrize("cmd", PS_NOT_BLOCKED)
def test_ps_not_blocked(cmd):
    assert decision_of(ps(cmd)) in (None, "allow"), cmd


def _guard_module():
    sys.path.insert(0, str(HOOK_PATH.parent))
    import danger_guard
    return danger_guard


@pytest.mark.parametrize("cmd", ["rm -rf /c", "rm -rf /c/", "rm -rf '/d/'", "rm -rf /c/*",
                                 "rm -rf /c/Users/me", "rm -rf /d/users/bob/"])
def test_git_bash_drive_root_asks_on_windows(monkeypatch, cmd):
    """Git Bash 의 `/c` 는 C: 드라이브 루트, `/c/Users/<이름>` 은 Windows 홈이다."""
    guard = _guard_module()
    monkeypatch.setattr(guard, "IS_WINDOWS", True)
    assert guard.ask_reason("Bash", cmd, ".")[0] == "ask-root-delete", cmd


@pytest.mark.parametrize("cmd", ["rm -rf /c", "rm -rf /c/", "rm -rf /c/*", "rm -rf /d/users/bob"])
def test_one_letter_top_level_dir_is_not_root_on_posix(monkeypatch, cmd):
    """Linux·macOS 의 `/c`·`/d/users/bob` 은 평범한 디렉터리일 뿐이다."""
    guard = _guard_module()
    monkeypatch.setattr(guard, "IS_WINDOWS", False)
    assert guard.ask_reason("Bash", cmd, ".") is None, cmd


def test_git_bash_drive_subdir_is_not_root_on_windows(monkeypatch):
    guard = _guard_module()
    monkeypatch.setattr(guard, "IS_WINDOWS", True)
    assert guard.ask_reason("Bash", "rm -rf /c/tmp/x", ".") is None


def test_prose_mentioning_disk_command_is_not_blocked():
    assert decision_of(bash('echo "mkfs should not be used"')) is None


def test_grep_for_dangerous_string_is_not_blocked():
    """위험한 문자열을 '데이터로' 다루는 명령은 막지 않는다.

    셰임 선행 줄은 붙을 수 있다 — PATH 한 줄일 뿐이고 grep 동작을 바꾸지 않는다.
    """
    assert decision_of(bash('grep -rn "rm -rf /" docs/')) not in ("deny", "ask")


# --- 셰임 선행 줄 ----------------------------------------------------------------


def test_bash_rm_is_not_rewritten():
    """Bash 명령은 건드리지 않는다. 명령을 바꾸면 권한 규칙이 바뀐 명령에 대해 평가돼
    `Bash(rm *)` 같은 사용자 허용 규칙이 맞지 않게 되고(실측), 그렇다고 allow 를 붙이면
    권한 체계를 통째로 우회한다. 셰임 PATH 는 SessionStart 가 맡는다."""
    assert payload_of(bash('rm -rf "$FOO/bar/baz" && echo done')) is None


def _session_start(env_file):
    ev = {"hook_event_name": "SessionStart", "source": "startup"}
    env = dict(os.environ, CLAUDE_ENV_FILE=str(env_file))
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(HOOK_PATH)], input=json.dumps(ev),
        capture_output=True, text=True, encoding="utf-8", env=env)


def test_session_start_puts_shims_first_on_path_for_later_bash_commands(tmp_path):
    env_file = tmp_path / "env.sh"
    proc = _session_start(env_file)
    assert proc.returncode == 0
    # SessionStart 의 stdout 은 모델 컨텍스트에 들어간다 — 아무것도 내지 않는다.
    assert not proc.stdout.strip()
    # startup/resume/clear/compact 마다 다시 불려 같은 줄이 여러 번 쌓여도 PATH 는 한 번만 는다.
    _session_start(env_file)
    # Git Bash 는 PATH 를 `:` 로 구분한 /c/... 형식으로 보여준다. cygpath 가 있으면 Windows 형식으로 돌려 비교한다.
    out = subprocess.run(
        [shutil.which("bash") or "bash", "-c", '. "$1"; . "$1"; r=$(command -v rm); p=$PATH; '
         'if command -v cygpath >/dev/null; then r=$(cygpath -w "$r"); p=$(cygpath -wp "$p"); fi; '
         'echo "$r"; echo "$p"', "_", str(env_file)],
        capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
    shim_dir = str(HOOK_PATH.parent / "shims")
    assert out[0] == os.path.join(shim_dir, "rm")
    assert out[1].split(os.pathsep).count(shim_dir) == 1


def test_session_start_without_env_file_is_harmless():
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(HOOK_PATH)],
        input=json.dumps({"hook_event_name": "SessionStart"}),
        capture_output=True, text=True, encoding="utf-8",
        env={k: v for k, v in os.environ.items() if k != "CLAUDE_ENV_FILE"})
    assert proc.returncode == 0 and not proc.stdout.strip()


def test_shim_prefix_keeps_other_tool_input_fields():
    """updatedInput 은 입력 객체 전체를 대체한다. command 만 넘기면 timeout·
    run_in_background 같은 필드가 조용히 사라진다."""
    ev = {"tool_name": "PowerShell", "tool_input": {
        "command": "Remove-Item x", "timeout": 600000, "run_in_background": True}}
    new = payload_of(ev)["hookSpecificOutput"]["updatedInput"]
    assert new["timeout"] == 600000
    assert new["run_in_background"] is True


def test_powershell_delete_gets_module_import_prefix():
    original = "Remove-Item -Recurse -Force .\\build"
    p = payload_of(ps(original))
    assert "permissionDecision" not in p["hookSpecificOutput"]
    new = p["hookSpecificOutput"]["updatedInput"]["command"]
    assert new.endswith(original)
    assert "Import-Module" in new and "RmShim" in new


@pytest.mark.parametrize("original", [
    "Get-ChildItem x | Remove-Item",
    "cd x; Remove-Item y",
    "if (Test-Path y) { Remove-Item y -Recurse }",
    "Get-ChildItem *.tmp | ForEach-Object { del $_ }",
    "$null = $(Remove-Item x)",
    "$null = Remove-Item x",
])
def test_powershell_delete_anywhere_in_command_gets_module_import_prefix(original):
    """삭제 동사가 명령 맨 앞이 아니어도(파이프·구분자·블록 안) 셰임이 붙어야 한다.
    붙지 않으면 그 삭제는 휴지통을 거치지 않고 영구 삭제된다."""
    p = payload_of(ps(original))
    assert "permissionDecision" not in p["hookSpecificOutput"]
    new = p["hookSpecificOutput"]["updatedInput"]["command"]
    assert new.endswith(original)
    assert "Import-Module" in new and "RmShim" in new


@pytest.mark.parametrize("cmd", ["Get-ChildItem -Recurse", "git rm --cached x"])
def test_powershell_without_delete_is_untouched(cmd):
    assert payload_of(ps(cmd)) is None


# --- 그 외 계약 -------------------------------------------------------------------


def test_other_tools_are_ignored():
    assert payload_of({"tool_name": "Read", "tool_input": {"file_path": "/x"}}) is None


def test_empty_command_is_ignored():
    assert payload_of(bash("   ")) is None


def test_malformed_event_does_not_crash():
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(HOOK_PATH)],
        input="not json", capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0
    assert not (proc.stdout or "").strip()


load_tests = collect(globals())
