-- Tests for init.lua. Run from the repo root: lua tests/test_init.lua

local failures = 0
local checks = 0

local function check(name, cond)
    checks = checks + 1
    if not cond then
        failures = failures + 1
        print("FAIL " .. name)
    else
        print("PASS " .. name)
    end
end

local function make_rex()
    local rex = {
        actions = {},
        binds = {},
        sets = {},
        calls = {},
        execs = {},
        close_windows = {},
        client_queue = {},
        session = {},
        layout = {},
        client = {},
    }

    rex.action = function(spec)
        rex.actions[spec.name] = spec
    end

    rex.bind = function(key, action)
        rex.binds[key] = action
    end

    rex.set = function(key, value)
        rex.sets[key] = value
    end

    rex.call = function(method, args)
        rex.calls[#rex.calls + 1] = { method = method, args = args }
        return {}, nil
    end

    rex.layout.block = function(spec)
        return spec
    end

    rex.layout.horizontal = function(ratio, before, after)
        return { kind = "horizontal", ratio = ratio, before = before, after = after }
    end

    rex.client.queue = function(name)
        rex.client_queue[#rex.client_queue + 1] = name
    end

    rex.exec = {
        start = function(argv, opts)
            rex.execs[#rex.execs + 1] = { argv = argv, opts = opts }
            return true, nil
        end,
    }

    rex.session.view = function()
        return rex.view_response, nil
    end

    rex.session.new_window = function(spec)
        rex.new_window_spec = spec
        return { block_ids = { "block:main", "block:side" } }, nil
    end

    rex.session.new_split = function(spec)
        rex.new_split_spec = spec
        return { block_ids = { "block:side" } }, nil
    end

    rex.session.close_window = function(spec)
        rex.close_windows[#rex.close_windows + 1] = spec
        return {}, nil
    end

    return rex
end

local function load_init()
    local chunk, err = loadfile("init.lua")
    if not chunk then
        error("cannot load init.lua: " .. tostring(err))
    end
    return chunk()
end

local function reset_globals()
    _G.rex = make_rex()
    package.loaded["rex-quota-sidebar"] = nil
    return _G.rex
end

-- 1. Default setup registers actions, key bindings, and the resume rule.
do
    local rex = reset_globals()
    local M = load_init()
    M.setup()

    check("default: new_tab_with_quota action", rex.actions.new_tab_with_quota ~= nil)
    check("default: toggle_quota_sidebar action", rex.actions.toggle_quota_sidebar ~= nil)
    check("default: smart_close_with_quota action", rex.actions.smart_close_with_quota ~= nil)
    check("default: cmd+t binding", rex.binds["cmd+t"] == "new_tab_with_quota")
    check("default: cmd+w binding", rex.binds["cmd+w"] == "smart_close_with_quota")
    check("default: shift+cmd+u binding", rex.binds["shift+cmd+u"] == "toggle_quota_sidebar")

    local rule = rex.sets["resume.trust.rex-quota-sidebar"]
    check("default: resume rule registered", rule ~= nil)
    if rule then
        check("default: resume run starts watch mode", rule.run[3] == "--watch")
        check("default: resume run interval 60", rule.run[5] == "60")
        check("default: resume run cache-ttl 45", rule.run[9] == "45")
        check("default: resume run ratio 0.86", rule.run[7] == "0.86")
        check("default: resume detect enabled", rule.detect == true)
        check("default: resume drops --watch flag", rule.flags["--watch"] == "drop")
    end
end

-- 2. Custom options are passed through to the resume argv and to the block command.
do
    local rex = reset_globals()
    local M = load_init()
    M.setup({
        key = false,
        default_on_new_tab = false,
        smart_close = false,
        resume = true,
        ratio = 0.75,
        interval = 30,
        cache_ttl = 10,
        logos = false,
        order = { "minimax", "cursor" },
        hide = { "copilot" },
        label = "quota",
    })

    check("custom: key binding disabled", rex.binds["shift+cmd+u"] == nil)
    check("custom: cmd+t disabled", rex.binds["cmd+t"] == nil)
    check("custom: cmd+w disabled", rex.binds["cmd+w"] == nil)

    local rule = rex.sets["resume.trust.rex-quota-sidebar"]
    check("custom: resume rule registered", rule ~= nil)
    if rule then
        local joined = table.concat(rule.run, " ")
        check("custom: --interval 30", joined:find("--interval 30", 1, true) ~= nil)
        check("custom: --ratio 0.75", joined:find("--ratio 0.75", 1, true) ~= nil)
        check("custom: --cache-ttl 10", joined:find("--cache-ttl 10", 1, true) ~= nil)
        check("custom: --no-logos", joined:find("--no-logos", 1, true) ~= nil)
        check("custom: --order minimax,cursor", joined:find("--order minimax,cursor", 1, true) ~= nil)
        check("custom: --hide copilot", joined:find("--hide copilot", 1, true) ~= nil)
    end

    -- opening a tab uses the configured ratio, label, and command flags
    rex.actions.new_tab_with_quota.run({}, {})
    local layout = rex.new_window_spec.layout
    check("custom: new window horizontal ratio", layout.kind == "horizontal" and layout.ratio == 0.75)
    check("custom: sidebar block labeled", layout.after.label == "quota")
    local cmd = layout.after.options.initial_input
    check("custom: command has watch flags", cmd:find("--watch --interval 30 --ratio 0.75 --cache-ttl 10", 1, true) ~= nil)
    check("custom: command has order", cmd:find('--order "minimax,cursor"', 1, true) ~= nil)
    check("custom: command has hide", cmd:find('--hide "copilot"', 1, true) ~= nil)
    check("custom: command has no logos", cmd:find("--no-logos", 1, true) ~= nil)
end

-- 3. toggle_quota_sidebar closes an existing sidebar block, else opens a split.
do
    local rex = reset_globals()
    local M = load_init()
    M.setup()
    rex.view_response = {
        session_id = "session:1",
        active_window_id = "window:1",
        windows = {
            {
                window_id = "window:1",
                layers = {
                    {
                        kind = "tiled",
                        blocks = {
                            { block_id = "block:main", label = "shell" },
                            { block_id = "block:side", label = "quota-sidebar" },
                        },
                        layout = { split = { split_id = "split:1" } },
                    },
                },
            },
        },
    }
    rex.actions.toggle_quota_sidebar.run({ session_id = "session:1" }, {})
    check("toggle: closes existing sidebar", #rex.calls == 1 and rex.calls[1].method == "block.close")
    check("toggle: closes right block", rex.calls[1].args.block_id == "block:side")
    check("toggle: does not split when closing", rex.new_split_spec == nil)

    rex.calls = {}
    rex.view_response = {
        session_id = "session:1",
        active_window_id = "window:1",
        windows = {
            {
                window_id = "window:1",
                layers = {
                    {
                        kind = "tiled",
                        blocks = { { block_id = "block:main", label = "shell" } },
                        layout = { split = { split_id = "split:1" } },
                    },
                },
            },
        },
    }
    rex.actions.toggle_quota_sidebar.run({ session_id = "session:1" }, {})
    check("toggle: opens split when missing", rex.new_split_spec ~= nil)
    check("toggle: split anchored to existing split", rex.new_split_spec.anchor_id == "split:1")
    check("toggle: split horizontal after", rex.new_split_spec.direction == "horizontal" and rex.new_split_spec.side == "after")
    check("toggle: split ratio 0.86", rex.new_split_spec.ratio == 0.86)
    check("toggle: split does not steal focus", rex.new_split_spec.focus == false)
    check("toggle: split block is quota-sidebar", rex.new_split_spec.layout.label == "quota-sidebar")
end

-- 4. Remote sessions use the cat-driven block and start the local pusher.
do
    local rex = reset_globals()
    local M = load_init()
    M.setup()
    rex.view_response = {
        session_id = "session:remote",
        active_window_id = "window:r",
        windows = { { window_id = "window:r", layers = {} } },
    }
    rex.actions.toggle_quota_sidebar.run({ session_id = "session:remote", server = "mac-mini" }, {})
    check("remote: new split created", rex.new_split_spec ~= nil)
    local layout = rex.new_split_spec.layout
    check("remote: remote block runs cat", layout.options.command ~= nil and layout.options.command[1] == "sh")
    check("remote: pusher started", #rex.execs == 1)
    if #rex.execs == 1 then
        local argv = rex.execs[1].argv
        local joined = table.concat(argv, " ")
        check("remote: pusher uses --push", joined:find("--push", 1, true) ~= nil)
        check("remote: pusher targets mac-mini", joined:find("--server mac-mini", 1, true) ~= nil)
        check("remote: pusher targets session", joined:find("--session session:remote", 1, true) ~= nil)
        check("remote: pusher targets block", joined:find("--block block:side", 1, true) ~= nil)
        check("remote: pusher detached", rex.execs[1].opts.detach == true)
    end
end

-- 5. smart_close_with_quota closes the window only when the sidebar would be left alone.
do
    local rex = reset_globals()
    local M = load_init()
    M.setup()

    -- focused shell with only the sidebar beside it -> close the window
    rex.view_response = {
        session_id = "session:1",
        active_window_id = "window:1",
        windows = {
            {
                window_id = "window:1",
                focused_block_id = "block:main",
                layers = {
                    {
                        kind = "tiled",
                        blocks = {
                            { block_id = "block:main", label = "shell" },
                            { block_id = "block:side", label = "quota-sidebar" },
                        },
                    },
                },
            },
        },
    }
    rex.actions.smart_close_with_quota.run({ session_id = "session:1", block_id = "block:main" }, {})
    check("smart close: closes window when sidebar is last pane", #rex.close_windows == 1)
    check("smart close: close is undoable", rex.close_windows[1].undoable == true)
    check("smart close: does not queue client.close", #rex.client_queue == 0)

    -- focused shell with another shell beside it -> normal close
    rex.close_windows = {}
    rex.client_queue = {}
    rex.view_response.windows[1].layers[1].blocks = {
        { block_id = "block:main", label = "shell" },
        { block_id = "block:other", label = "shell" },
        { block_id = "block:side", label = "quota-sidebar" },
    }
    rex.actions.smart_close_with_quota.run({ session_id = "session:1", block_id = "block:main" }, {})
    check("smart close: normal close with other panes", #rex.close_windows == 0 and #rex.client_queue == 1)
    check("smart close: queues client.close", rex.client_queue[1] == "client.close")

    -- focused sidebar -> just close the sidebar pane
    rex.close_windows = {}
    rex.client_queue = {}
    rex.actions.smart_close_with_quota.run({ session_id = "session:1", block_id = "block:side" }, {})
    check("smart close: focused sidebar is a normal close", #rex.close_windows == 0 and #rex.client_queue == 1)
end

-- 6. resume=false skips the resume rule.
do
    local rex = reset_globals()
    local M = load_init()
    M.setup({ resume = false })
    check("resume disabled: no resume rule", rex.sets["resume.trust.rex-quota-sidebar"] == nil)
end

print(string.format("\n%d checks, %d failed", checks, failures))
if failures > 0 then
    os.exit(1)
end
