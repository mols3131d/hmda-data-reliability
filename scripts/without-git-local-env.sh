#!/bin/sh
set -e

# Git hooks export repository state that can redirect Git in test repositories.
git_local_vars=$(git rev-parse --local-env-vars)
for git_local_var in $git_local_vars; do
    unset "$git_local_var"
done

exec "$@"
