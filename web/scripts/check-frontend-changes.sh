#!/usr/bin/env bash
set -eo pipefail

project=$1
shift
related=false
if [[ $1 == --related ]]; then
  related=true
  shift
fi
case "$project" in
  web|mobile) cd "$project" ;;
  *) exit 2 ;;
esac

# 改名按删除和新增处理，旧路径也可能影响共享契约或语言包。
git diff --relative --no-renames -z --name-status "$@" -- . | (
  lint=()
  lint_all=false
  sources=()
  chat_content=false
  mobile_tests=()
  mobile_all=false
  types=false
  i18n=
  while IFS= read -r -d '' status && IFS= read -r -d '' file; do
    code=false
    case "$file" in
      *.[jt]s|*.[jt]sx|*.[cm][jt]s) code=true ;;
    esac
    case "$project/$file" in
      web/src/app/ops-analysis/*|web/src/locales/en.json|web/src/locales/zh.json|web/scripts/ops-analysis-i18n-check-test.ts)
        i18n=test:ops-analysis-i18n ;;
      mobile/src/*.[jt]s|mobile/src/*.[jt]sx|mobile/src/*.json|mobile/scripts/mobile-i18n-check.mjs)
        i18n=test:i18n ;;
    esac

    case "$project/$file" in
      "$project"/eslint.config.*) lint_all=true ;;
      web/scripts/*|web/packages/isoflow/*) ;;
      *) if $code && [[ $status != D ]]; then lint+=("$file"); fi ;;
    esac

    if $related && [[ $project == mobile ]]; then
      # 移动端的 Node 测试按功能读源码，无法通过 import 图推断关联。
      case "$file" in
        src/app/todo/*|src/features/todo/*)
          mobile_tests+=(test:todo test:monitor-assets test:platform-shell) ;;
        src/app/monitor/*|src/features/monitor/*|src/app/assets/*|src/features/assets/*)
          mobile_tests+=(test:monitor-assets test:platform-shell) ;;
        src/app/conversation/*|src/app/conversations/*)
          mobile_tests+=(test:conversation test:platform-shell test:android-file-chooser) ;;
        src/app/profile/*|src/app/workbench/*|src/features/workbench/*|src/app/search/*)
          mobile_tests+=(test:conversation test:platform-shell) ;;
        src/app/login/*)
          mobile_tests+=(test:h5-auth test:im-login) ;;
        *.md|scripts/mobile-i18n-check.mjs) ;;
        *) mobile_all=true ;;
      esac
    elif $related; then
      if [[ $file == packages/chat-content/* ]]; then chat_content=true; fi
      if $code && [[ $status != D && ( $file == src/* || $file == packages/chat-content/src/* ) ]]; then
        sources+=("$file")
      fi
    fi

    case "$file" in
      package.json|pnpm-lock.yaml|pnpm-workspace.yaml|tsconfig*.json|next.config.*|packages/*/package.json|src/app/*/package.json|*.d.ts)
        types=true; continue ;;
      *.test.*|*.spec.*|*/__tests__/*) continue ;;
    esac
    if ! $code; then continue; fi
    case "$file" in
      src/app/'(core)'/*|src/app/api/*|src/app/auth/*|src/*/types/*|src/*/types.ts|src/*/interfaces/*|src/*/interfaces.ts)
        types=true ;;
      src/app/*/*|src/features/*/*)
        if [[ $status == D ]]; then types=true; fi ;;
      src/*|packages/*) types=true ;;
    esac
  done

  if $lint_all; then
    pnpm lint
  else
    for ((i = 0; i < ${#lint[@]}; i += 20)); do
      pnpm eslint -- "${lint[@]:i:20}"
    done
  fi
  if $types; then pnpm type-check; fi
  if [[ -n $i18n ]]; then pnpm "$i18n"; fi
  if $mobile_all; then
    pnpm run test:node:features
  elif (( ${#mobile_tests[@]} )); then
    printf '%s\n' "${mobile_tests[@]}" | sort -u | while read -r suite; do pnpm run "$suite"; done
  fi
  if $chat_content; then pnpm exec vitest run packages/chat-content/__tests__; fi
  if (( ${#sources[@]} )); then
    if ! $types && [[ ! -f 'src/app/monitor/dashboards/objects/(enterprise)-metadata.ts' ]]; then
      pnpm prepare-enterprise
    fi
    pnpm exec node scripts/check-frontend-changes-related.mjs "${sources[@]}"
  fi
)
