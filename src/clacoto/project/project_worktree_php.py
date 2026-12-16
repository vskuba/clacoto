"""
Deprecated alias of the PHP worktree suite: the tool package `php_` owns it now.

Search: deprecated php worktree alias, old project worktree php names, php suite re-export.

The core/tools split moved the PHP suite mechanics (a php-fpm container over a worktree copy)
into the tool package `clacoto.php_.php_worktree`; the names there are `php_worktree_test`,
`php_worktree_run` and `php_worktree_up`. This module keeps the old `project_worktree_php_*`
names for consumers that import them from `project/`; new code imports the tool directly, and
the core `project.project_worktree` does.
"""
from clacoto.php_.php_worktree import php_worktree_run as project_worktree_php_run
from clacoto.php_.php_worktree import php_worktree_test as project_worktree_php_test
from clacoto.php_.php_worktree import php_worktree_up as project_worktree_php_up
