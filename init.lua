local M = {}

local function script_dir()
    local src = debug.getinfo(1, "S").source
    if src:sub(1, 1) == "@" then
        src = src:sub(2)
    end
    return src:match("^(.*[/\\])") or "./"
end

local function active_window(view)
    for _, win in ipairs(view.windows or {}) do
        if win.window_id == view.active_window_id then
            return win
        end
    end
    return nil
end

function M.setup(opts)
    opts = opts or {}
    local key = opts.key
    if key == nil then
        key = "shift+cmd+u"
    end
    local default_on_new_tab = opts.default_on_new_tab
    if default_on_new_tab == nil then
        default_on_new_tab = true
    end
    local ratio = opts.ratio or 0.86
    local interval = opts.interval or 60
    local label = opts.label or "quota-sidebar"
    local logos = opts.logos
    if logos == nil then
        logos = true
    end
    local smart_close = opts.smart_close
    if smart_close == nil then
        smart_close = true
    end
    local cache_ttl = opts.cache_ttl
    if cache_ttl == nil then
        cache_ttl = 45
    end
    local resume = opts.resume
    if resume == nil then
        resume = true
    end
    local order_csv = (type(opts.order) == "table" and #opts.order > 0) and table.concat(opts.order, ",") or nil
    local hide_csv = (type(opts.hide) == "table" and #opts.hide > 0) and table.concat(opts.hide, ",") or nil

    local py_script = script_dir() .. "quota_sidebar.py"
    local flags = string.format("--watch --interval %d --ratio %.2f --cache-ttl %d", interval, ratio, cache_ttl)
    if not logos then
        flags = flags .. " --no-logos"
    end
    if order_csv then
        flags = flags .. string.format(' --order "%s"', order_csv)
    end
    if hide_csv then
        flags = flags .. string.format(' --hide "%s"', hide_csv)
    end
    local quota_cmd = string.format('python3 "%s" %s\n', py_script, flags)
    local watch_argv = {
        "python3",
        py_script,
        "--watch",
        "--interval", tostring(interval),
        "--ratio", string.format("%.2f", ratio),
        "--cache-ttl", tostring(cache_ttl),
    }
    if not logos then
        table.insert(watch_argv, "--no-logos")
    end
    if order_csv then
        table.insert(watch_argv, "--order")
        table.insert(watch_argv, order_csv)
    end
    if hide_csv then
        table.insert(watch_argv, "--hide")
        table.insert(watch_argv, hide_csv)
    end

    local function main_block()
        return rex.layout.block{
            flavor = "com.superlogical.terminal.shell",
        }
    end

    local function quota_block()
        return rex.layout.block{
            flavor = "com.superlogical.terminal.shell",
            label = label,
            options = {
                initial_input = quota_cmd,
            },
        }
    end

    local function remote_quota_block()
        return rex.layout.block{
            flavor = "com.superlogical.terminal.shell",
            label = label,
            options = {
                command = { "sh", "-c", "stty -echo -icanon -isig 2>/dev/null; exec cat" },
            },
        }
    end

    local function start_remote_pusher(server, session_id, block_id)
        if not server or not session_id or not block_id then
            return
        end
        local argv = {
            "python3",
            py_script,
            "--push",
            "--server", server,
            "--session", session_id,
            "--block", block_id,
            "--interval", tostring(interval),
            "--ratio", string.format("%.2f", ratio),
            "--cache-ttl", tostring(cache_ttl),
        }
        if not logos then
            table.insert(argv, "--no-logos")
        end
        if order_csv then
            table.insert(argv, "--order")
            table.insert(argv, order_csv)
        end
        if hide_csv then
            table.insert(argv, "--hide")
            table.insert(argv, hide_csv)
        end
        local _, exec_err = rex.exec.start(argv, { detach = true })
        if exec_err ~= nil then error(exec_err, 0) end
    end

    rex.action{
        name = "new_tab_with_quota",
        title = "New Tab with Quota Sidebar",
        run = function(ctx, args)
            local is_remote = ctx.server ~= nil
            local side_block = is_remote and remote_quota_block() or quota_block()
            local win_res, err = rex.session.new_window{
                layout = rex.layout.horizontal(ratio, main_block(), side_block),
            }
            if err ~= nil then error(err, 0) end
            if is_remote and win_res and win_res.block_ids and win_res.block_ids[2] then
                local sid = ctx.session_id
                if not sid then
                    local view = rex.session.view{}
                    sid = view and view.session_id
                end
                start_remote_pusher(ctx.server, sid, win_res.block_ids[2])
            end
        end,
    }

    rex.action{
        name = "toggle_quota_sidebar",
        title = "Toggle Quota Sidebar",
        run = function(ctx, args)
            local view, err = rex.session.view{}
            if err ~= nil then error(err, 0) end
            if not view then return end

            local win = active_window(view)
            if not win then return end

            local tiled_layer = nil
            for _, layer in ipairs(win.layers or {}) do
                if layer.kind == "tiled" then
                    tiled_layer = layer
                end
                for _, b in ipairs(layer.blocks or {}) do
                    if b.label == label then
                        local _, close_err = rex.call("block.close", {
                            session_id = ctx.session_id or view.session_id,
                            block_id = b.block_id,
                        })
                        if close_err ~= nil then error(close_err, 0) end
                        return
                    end
                end
            end

            local anchor_id = nil
            if tiled_layer and tiled_layer.layout then
                if tiled_layer.layout.split then
                    anchor_id = tiled_layer.layout.split.split_id
                else
                    anchor_id = tiled_layer.layout.block_id
                end
            end

            local is_remote = ctx.server ~= nil
            local side_block = is_remote and remote_quota_block() or quota_block()
            local split_res, split_err = rex.session.new_split{
                anchor_id = anchor_id,
                direction = "horizontal",
                side = "after",
                ratio = ratio,
                focus = false,
                layout = side_block,
            }
            if split_err ~= nil then error(split_err, 0) end
            if is_remote and split_res and split_res.block_ids and split_res.block_ids[1] then
                start_remote_pusher(ctx.server, ctx.session_id or view.session_id, split_res.block_ids[1])
            end
        end,
    }

    rex.action{
        name = "smart_close_with_quota",
        title = "Smart Close Pane/Tab with Quota Sidebar",
        run = function(ctx, args)
            local view, err = rex.session.view{}
            if err ~= nil then error(err, 0) end
            if not view then return end

            local win = active_window(view)
            if not win then
                rex.client.queue("client.close")
                return
            end

            local focused_id = ctx.block_id or win.focused_block_id
            local sidebar_count = 0
            local other_count = 0
            local focused_is_sidebar = false

            for _, layer in ipairs(win.layers or {}) do
                for _, b in ipairs(layer.blocks or {}) do
                    if b.label == label then
                        sidebar_count = sidebar_count + 1
                        if b.block_id == focused_id then
                            focused_is_sidebar = true
                        end
                    else
                        other_count = other_count + 1
                    end
                end
            end

            if sidebar_count > 0 and not focused_is_sidebar and other_count <= 1 then
                local _, close_err = rex.session.close_window{
                    window_id = win.window_id,
                    undoable = true,
                }
                if close_err ~= nil then error(close_err, 0) end
                return
            end

            rex.client.queue("client.close")
        end,
    }

    if default_on_new_tab then
        rex.bind("cmd+t", "new_tab_with_quota")
    end
    if smart_close then
        rex.bind("cmd+w", "smart_close_with_quota")
    end
    if key and key ~= false then
        rex.bind(key, "toggle_quota_sidebar")
    end
    if resume and type(rex.set) == "function" then
        rex.set("resume.trust.rex-quota-sidebar", {
            command = {
                { "Python", "python3", "python3.9", "python3.10", "python3.11", "python3.12", "python3.13", "python3.14" },
                py_script,
            },
            flags = {
                ["--watch"] = "drop",
                ["--interval"] = { "drop", values = 1 },
                ["--ratio"] = { "drop", values = 1 },
                ["--cache-ttl"] = { "drop", values = 1 },
                ["--no-logos"] = "drop",
                ["--order"] = { "drop", values = 1 },
                ["--hide"] = { "drop", values = 1 },
            },
            run = watch_argv,
            detect = true,
        })
    end
end

return M
