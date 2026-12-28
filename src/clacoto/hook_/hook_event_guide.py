"""What every Claude Code hook event does, in own words: when it runs, what it gets, what it may answer.

Search: hook event description, when does a hook run, hook event guide, what a hook receives, what a hook can answer
Documentation: widget

Each guide is four texts written after the hooks reference of Claude Code: `runs` — when the event
fires and what for, `matcher` — what the matcher of the settings filters, `receives` — the fields
of the input beside the common ones, `answers` — what the answer or exit code 2 changes. A new event
in `HOOK_EVENTS` needs its guide here; the test holds the two lists together.
"""

_TOOL_MATCHER = 'The tool name: Bash, Edit|Write, mcp__.*'
_NO_MATCHER = 'None: the hook runs every time.'

HOOK_EVENT_GUIDES = {
    'SessionStart': (
        'Runs when a session starts, resumes, is cleared, compacted or forked. The first prompt waits until '
        'the hook finishes, so Claude already has its context.',
        'How the session started: startup, resume, clear, compact, fork',
        'source, and when known model, agent_type, session_title; for a resumed session also how old the last '
        'answer is and how many tokens it sends again.',
        'Cannot stop the session. additionalContext or plain text goes to Claude before the first prompt. '
        'It can also set the session title, give the first message, name files to watch and reload the skills.'),
    'Setup': (
        'Runs only when Claude Code is started with --init-only, or with --init or --maintenance together with -p. '
        'It is for installing dependencies or cleaning up once, from CI or a script.',
        'The flag: init, maintenance',
        'trigger: init or maintenance.',
        'Cannot stop anything: every answer is dropped and any exit code lets the run go on. '
        'It can save environment variables through the file in CLAUDE_ENV_FILE.'),
    'UserPromptSubmit': (
        'Runs when a prompt is sent, before Claude sees it. It also runs for prompts Claude Code sends itself: '
        'a scheduled task, a background subagent reporting back, a message from another session. '
        'The default limit is 30 seconds.',
        _NO_MATCHER,
        'prompt with the text as typed, attachments, and session_title when there is one.',
        'decision: block or exit code 2 rejects the prompt and shows the reason to the person. '
        'additionalContext or plain text is added for Claude beside the prompt. It can also set the session title.'),
    'UserPromptExpansion': (
        'Runs when a command the person typed, such as /deploy, turns into its full prompt, before Claude gets it. '
        'A command typed by hand does not go through PreToolUse, so this is the place to check it.',
        'The command name',
        'expansion_type, command_name, command_args, command_source and prompt.',
        'decision: block or exit code 2 stops the command and shows the reason to the person. '
        'additionalContext is added for Claude beside the expanded prompt.'),
    'PreSkillShellCommand': (
        'Runs before a shell command written inside a skill is run while the skill loads. '
        'PreToolUse does not see these commands.',
        'The tool that runs the command: Bash, PowerShell',
        'tool_name, tool_input.command, command_name, command_source and invoked_by: who called the skill.',
        'Can only block: permissionDecision deny, ask or defer, decision: block or exit code 2 skip the command. '
        'The skill still loads, and Claude reads the reason in place of the output.'),
    'PreToolUse': (
        'Runs after Claude has prepared a tool call and before the tool starts. '
        'This is the main place to forbid, allow or change what Claude is about to do.',
        _TOOL_MATCHER,
        'tool_name, tool_input with the arguments, and tool_use_id.',
        'permissionDecision: deny stops the call and tells Claude why, ask shows the question to the person, '
        'allow skips the question, defer leaves the call for later in a non-interactive run. updatedInput replaces the arguments, '
        'additionalContext is added for Claude. Exit code 2 works as deny. '
        'Of several answers the strictest wins: deny, defer, ask, allow.'),
    'PermissionRequest': (
        'Runs when Claude Code is about to ask the person for a permission, or would refuse by itself because nobody '
        'can be asked. Calls that need no permission do not come here.',
        _TOOL_MATCHER,
        'tool_name, tool_input, and permission_suggestions: the rules Claude Code offers to add.',
        'The decision object answers for the person: behavior allow or deny. With allow it can also change the '
        'arguments (updatedInput) and save permission rules, with deny it can give a message and stop Claude. '
        'Exit code 2 is not read as a decision.'),
    'PermissionDenied': (
        'Runs when auto mode refuses a tool call. It does not run when the person says no, '
        'when a PreToolUse hook blocks, or when a deny rule matches.',
        _TOOL_MATCHER,
        'tool_name, tool_input, tool_use_id and reason: why the call was refused.',
        'retry: true tells Claude it may try the call again; the refusal itself stays. '
        'It is ignored when auto mode gave no verdict at all.'),
    'PostToolUse': (
        'Runs right after a tool finished successfully. The work is already done, so the hook cannot undo it; '
        'it checks the result, formats files or tells Claude more.',
        _TOOL_MATCHER,
        'tool_name, tool_input, tool_response with the result, and duration_ms.',
        'additionalContext is added for Claude beside the result. decision: block or exit code 2 shows Claude the '
        'reason, though the tool has already run. updatedToolOutput replaces what Claude sees of the result.'),
    'PostToolUseFailure': (
        'Runs when a tool started and then failed. It does not run for a call refused before the start: '
        'an unknown tool, a wrong argument, a denied permission.',
        _TOOL_MATCHER,
        'tool_name, tool_input, error with the text of the failure, is_interrupt and duration_ms.',
        'additionalContext is added for Claude beside the error. decision: block or exit code 2 shows Claude the '
        'reason; the failure itself stays.'),
    'PostToolBatch': (
        'Runs once when all tool calls of one step are finished, before the next request to the model. '
        'PostToolUse runs for every tool alone, this one for all of them together.',
        _NO_MATCHER,
        'tool_calls: every call of the step with its arguments and the result as Claude sees it.',
        'additionalContext is added once before the next request. '
        'decision: block or exit code 2 stops the work before that request.'),
    'Notification': (
        'Runs when Claude Code sends a notification: it waits for a permission or for an answer, a sign-in finished, '
        'a background session needs you or is done, a usage limit ended. It runs even when desktop notifications are off.',
        'The kind of notification: permission_prompt, idle_prompt, agent_needs_input, agent_completed and others',
        'message, notification_type, and title when there is one.',
        'Cannot stop or change the notification. It is for your own signal: a sound, a message to a phone.'),
    'MessageDisplay': (
        'Runs while the answer of Claude appears on the screen, once for every group of finished lines. '
        'The terminal waits for the hook, so it has to be fast; the default limit is 10 seconds.',
        _NO_MATCHER,
        'turn_id, message_id, index of the group, final for the last one, and delta with the new lines.',
        'displayContent replaces these lines on the screen only. The saved conversation and what Claude sees stay '
        'as they were. After a failure the original text is shown.'),
    'SubagentStart': (
        'Runs when Claude starts a subagent or continues an old one, '
        'and each time a teammate of an agent team takes a new message.',
        'The type of the agent: general-purpose, Explore, Plan or your own name',
        'agent_id and agent_type.',
        'Cannot stop the subagent. additionalContext is added at the start of its conversation.'),
    'SubagentStop': (
        'Runs when a subagent has finished its answer. '
        'It also runs for the small internal agents of Claude Code; their agent_type can be empty.',
        'The type of the agent, as for SubagentStart',
        'agent_id, agent_type, agent_transcript_path, last_assistant_message, stop_hook_active, '
        'background_tasks and session_crons.',
        'decision: block, additionalContext or exit code 2 makes the subagent go on, and it reads the text.'),
    'TaskCreated': (
        'Runs when a task is being added to the task list of Claude. '
        'It can hold a rule for names or ask for a description.',
        _NO_MATCHER,
        'task_id, task_subject, and when known task_description and teammate_name.',
        'decision: block or exit code 2 deletes the task and gives Claude the reason.'),
    'TaskCompleted': (
        'Runs when a task is being marked as done, and when a teammate ends its turn with tasks still open. '
        'It can ask for passing tests before a task is closed.',
        _NO_MATCHER,
        'task_id, task_subject, and when known task_description and teammate_name.',
        'decision: block or exit code 2 keeps the task open and gives Claude the reason.'),
    'Stop': (
        'Runs when Claude has finished its answer in the main conversation. '
        'It does not run after an interrupt or an error of the API: they have events of their own.',
        _NO_MATCHER,
        'last_assistant_message, stop_hook_active: Claude is already going on because of such a hook, '
        'background_tasks and session_crons: what still works or waits.',
        'decision: block, additionalContext or exit code 2 makes Claude go on, and it reads the text. '
        'After eight times in a row without a tool call Claude Code ends the turn anyway.'),
    'StopFailure': (
        'Runs instead of Stop when the turn ends because of an error of the API: a usage limit, a sign-in, a server error.',
        'The kind of error: rate_limit, authentication_failed, server_error and others',
        'error, error_details, and last_assistant_message with the text of the error.',
        'Changes nothing: the answer and the exit code are ignored. It is for a log or an alert.'),
    'Interrupt': (
        'Runs when the turn of the main conversation is interrupted, for example with Esc. '
        'You can send the next prompt while it runs. It does not run while Claude Code is closing.',
        'Who interrupted: user, session, system',
        'source, reason: stop, permission_denied, rewind or other, and via: terminal or client.',
        'Changes nothing: the answer and the exit code are ignored. It is for a log or for cleaning up.'),
    'TeammateIdle': (
        'Runs when a teammate of an agent team has finished its turn and is about to wait. '
        'It can check that the work is really complete.',
        _NO_MATCHER,
        'teammate_name.',
        'decision: block or exit code 2 makes the teammate go on with the reason. '
        'continue: false lets it wait, even when another hook blocks.'),
    'InstructionsLoaded': (
        'Runs when a CLAUDE.md file or a rule from .claude/rules is loaded: at the start of the session, and later '
        'when Claude opens a folder or a file with rules of its own.',
        'Why it was loaded: session_start, nested_traversal, path_glob_match, include, compact',
        'file_path, memory_type, load_reason, and what caused a later load.',
        'Changes nothing: the file is loaded anyway. It is for a log of which instructions were in force.'),
    'ConfigChange': (
        'Runs when a settings file, a skill, a command or an agent file changes while the session is open.',
        'Whose settings: user_settings, project_settings, local_settings, policy_settings, skills',
        'source, and file_path of the changed file.',
        'decision: block or exit code 2 keeps the session on the old settings; nobody is told about it. '
        'Settings of an administrator cannot be blocked.'),
    'CwdChanged': (
        'Runs when a command changes the working folder, for example cd. '
        'It is for loading the environment of the new folder.',
        _NO_MATCHER,
        'old_cwd and new_cwd.',
        'Cannot stop the change. watchPaths sets which files FileChanged watches; '
        'variables can be saved through the file in CLAUDE_ENV_FILE.'),
    'DirectoryAdded': (
        'Runs after a working folder is added to an open session with /add-dir or by a program over the SDK. '
        'It works in the background, nobody waits for it.',
        'How it was added: slash_command, register_repo_root',
        'directory and source.',
        'Cannot stop it: the folder is already added. After /add-dir Claude reads the systemMessage of the hook.'),
    'FileChanged': (
        'Runs when a watched file changes on the disk, whoever changed it: Claude, a script or another program.',
        'The names of the files to watch: .envrc|.env. The same value chooses which hooks run.',
        'file_path and event: change, add or unlink.',
        'Cannot stop the change. watchPaths sets the list of watched files; '
        'variables can be saved through the file in CLAUDE_ENV_FILE.'),
    'WorktreeCreate': (
        'Runs when Claude Code needs a separate copy of the project: --worktree, a subagent in isolation, '
        'a background session. The hook makes the copy itself, in place of git worktree.',
        _NO_MATCHER,
        'name of the new copy.',
        'Must give the path of the folder: the last line it prints, or worktreePath in an HTTP answer. '
        'Any other exit code than 0, or no path, means the copy is not created.'),
    'WorktreeRemove': (
        'Runs when a copy made by a WorktreeCreate hook is being removed. '
        'The hook deletes the folder itself and should first look for work that was not saved.',
        _NO_MATCHER,
        'worktree_path.',
        'Exit code 0: Claude Code does nothing more, even if the folder is still there. '
        'Another code: the removal fails when the folder still exists. The rest of the answer is dropped.'),
    'PreCompact': (
        'Runs before the conversation is compacted into a summary, by /compact or by itself when the context is nearly full.',
        'What started it: manual, auto',
        'trigger and custom_instructions: the words typed after /compact.',
        'decision: block or exit code 2 stops the compaction. Without a block, '
        'the text the hook prints becomes instructions for the summary.'),
    'PostCompact': (
        'Runs after the conversation was compacted. It is for saving the summary or updating something outside.',
        'What started it: manual, auto',
        'trigger and compact_summary with the text of the summary.',
        'Changes nothing: the compaction is already done.'),
    'PreModelSwitch': (
        'Runs before the model changes at the request of the person or of a program. '
        'Changes Claude Code makes by itself come only to PostModelSwitch. The default limit is 30 seconds.',
        'The name of the new model: claude-opus-5, .*opus.*',
        'from_model, to_model, requested_model, source, and what sending the conversation to the new model costs.',
        'permissionDecision: deny or exit code 2 cancels the change and shows the reason, ask asks the person, '
        'allow skips the question. No answer in time also cancels the change.'),
    'PostModelSwitch': (
        'Runs after the model of the session changed for any reason: a request, an automatic replacement, '
        'plan mode, a resumed session.',
        'The name of the new model, as for PreModelSwitch',
        'The same fields as PreModelSwitch; source can also be auto or resume.',
        'Cannot return the old model. additionalContext or plain text goes to Claude with the next request.'),
    'Elicitation': (
        'Runs when an MCP server asks the person for data in the middle of its work: a form or a page to open. '
        'The hook can answer before a window appears.',
        'The name of the MCP server',
        'mcp_server_name, message, and when known mode, url, elicitation_id and requested_schema: the fields of the form.',
        'action: accept answers with the values in content, decline refuses, cancel cancels; no window appears. '
        'Exit code 2 or decision: block also refuses. No answer: the person sees the window.'),
    'ElicitationResult': (
        'Runs after the person answered the request of an MCP server and before the answer is sent. '
        'It does not run when an Elicitation hook has answered.',
        'The name of the MCP server',
        'mcp_server_name, action of the person, and when known mode, elicitation_id and content.',
        'action: accept sends the values of the hook in place of the typed ones, decline sends a refusal, cancel cancels. '
        'Exit code 2 or decision: block also refuses. No answer: the words of the person go as they are.'),
    'SessionEnd': (
        'Runs when the session ends: exit, /clear, /resume into another session, a sign-out. '
        'It has only 1.5 seconds unless a longer limit is set.',
        'Why it ended: clear, resume, logout, prompt_input_exit, other',
        'reason.',
        'Cannot stop the end, and the answer is dropped. It is for cleaning up and saving statistics.'),
}


def hook_event_guide(name: str) -> dict:
    """The guide of one event: `runs`, `matcher`, `receives`, `answers`; {} when the event is unknown.

    Search: hook event guide by name, describe a hook event
    """
    texts = HOOK_EVENT_GUIDES.get(str(name or ''))
    return dict(zip(('runs', 'matcher', 'receives', 'answers'), texts)) if texts else {}
