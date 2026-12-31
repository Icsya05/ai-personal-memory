package app.shiyi.memory;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.os.Bundle;
import android.view.WindowManager;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.lang.reflect.Method;
import java.net.InetAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import org.json.JSONArray;
import org.json.JSONObject;

/** Runs only in the separate synthetic-test APK assembled for device acceptance. */
public final class LocalAcceptance extends Instrumentation {
    private static final String PACKAGE = "app.shiyi.memory.mcpfixture";
    private static final String TOPIC = "分桶验收";
    private static final String TASK = "T123456789ABC";
    private static final String ENTRY = "aabbccddeeff00112233445566778899";
    private Bundle arguments;
    private MainActivity app;
    private Method dispatcher;

    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        arguments = args;
        start();
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    @Override public void onStart() {
        Bundle report = new Bundle();
        int status = Activity.RESULT_CANCELED;
        try {
            check(PACKAGE.equals(getTargetContext().getPackageName()), "isolation");
            boolean restart = "restart".equals(arguments.getString("phase"));
            Intent intent = new Intent(getTargetContext(), MainActivity.class);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            app = (MainActivity) startActivitySync(intent);
            runOnMainSync(() -> check(
                (app.getWindow().getAttributes().flags & WindowManager.LayoutParams.FLAG_SECURE) == 0,
                "MainActivity must allow system screenshots"));
            dispatcher = MainActivity.class.getDeclaredMethod("dispatch", String.class, JSONObject.class);
            dispatcher.setAccessible(true);
            recordAndCheck(restart);
            status = Activity.RESULT_OK;
            report.putString("result", restart ? "PASS Android process restart" : "PASS Android local MCP and TaskStore");
        } catch (Throwable error) {
            report.putString("failure", error.getClass().getSimpleName() + ": " + error.getMessage());
        } finally {
            if (app != null) runOnMainSync(() -> app.finish());
            finish(status, report);
        }
    }

    private JSONObject run(String op, Object... args) throws Exception {
        return (JSONObject) dispatcher.invoke(app, op, Engine.obj(args));
    }

    private JSONObject request(JSONObject grant, String token, String method, JSONObject params, int status)
            throws Exception {
        int port = grant.getInt("port");
        byte[] body = Engine.obj("jsonrpc", "2.0", "id", 1, "method", method, "params", params)
            .toString().getBytes(StandardCharsets.UTF_8);
        try (Socket socket = new Socket(InetAddress.getByName("127.0.0.1"), port)) {
            socket.setSoTimeout(5000);
            String headers = "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:" + port
                + "\r\nContent-Type: application/json\r\nAccept: application/json, text/event-stream\r\n"
                + "Authorization: Bearer " + token + "\r\nContent-Length: " + body.length + "\r\n\r\n";
            socket.getOutputStream().write(headers.getBytes(StandardCharsets.US_ASCII));
            socket.getOutputStream().write(body);
            BufferedReader in = new BufferedReader(new InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8));
            String line = in.readLine();
            check(line != null && line.startsWith("HTTP/1.1 " + status + " "), method + " status");
            if (status != 200) return new JSONObject();
            while ((line = in.readLine()) != null && !line.isEmpty()) {}
            return new JSONObject(in.readLine()).getJSONObject("result");
        }
    }

    private JSONObject call(JSONObject grant, String name, JSONObject args, boolean denied) throws Exception {
        JSONObject result = request(grant, grant.getString("token"), "tools/call",
            Engine.obj("name", name, "arguments", args), 200);
        check(result.getBoolean("isError") == denied, name + " outcome");
        return new JSONObject(result.getJSONArray("content").getJSONObject(0).getString("text"));
    }

    private void recordAndCheck(boolean restart) throws Exception {
        check(!run("cloudSession").has("binding"), "unexpected account on fixture");
        JSONObject task = Engine.obj("id", TASK, "title", "合成任务", "goal", "写清分桶步骤", "status", "active");
        JSONObject entry = Engine.obj("id", ENTRY, "task_id", TASK, "kind", "attempt",
            "title", "合成记录", "body", "合成任务证据");
        if (!restart) {
            check(run("list").getJSONArray("memories").length() == 0, "ordinary library must be fresh");
            JSONObject state = run("cloudTasks");
            check(state.getJSONArray("rows").length() == 0, "task library must be fresh");
            JSONObject saved = run("taskSave", "stamp", state.getString("stamp"), "item", task);
            check(saved.getBoolean("ok"), "task save");
            check(!run("taskSave", "stamp", state.getString("stamp"), "item", entry).getBoolean("ok"), "stale task stamp");
            JSONObject added = run("taskSave", "stamp", saved.getString("stamp"), "item", entry);
            check(added.getBoolean("ok"), "entry save");
            check(run("taskSave", "stamp", added.getString("stamp"), "item", entry).getBoolean("ok"), "entry retry");
            run("save", "topic", TOPIC, "text", "分桶验收只留本机", "share", false);
            run("save", "topic", TOPIC, "text", "分桶验收已过期", "share", true,
                "occurred_on", "2000-01-01", "valid_until", "2000-01-02");
        }
        JSONArray taskRows = run("cloudTasks").getJSONArray("rows");
        check(taskRows.length() == 2 && taskRows.getJSONObject(1).getString("id").equals(ENTRY), "task persistence");

        JSONObject reader = run("start", "desktop", false, "write", false);
        String key = reader.getString("token");
        request(reader, "synthetic-wrong", "tools/list", new JSONObject(), 401);
        JSONObject init = request(reader, key, "initialize", Engine.obj("protocolVersion", "2025-11-25"), 200);
        check(init.getString("protocolVersion").equals("2025-11-25"), "negotiated version");
        check(request(reader, key, "tools/list", new JSONObject(), 200).getJSONArray("tools").length() == 1, "read-only tool list");
        JSONObject evidence = Engine.obj("source_id", "synthetic-source-one", "topic", TOPIC,
            "text", "分桶验收写入", "kind", "experience", "subject", "self", "occurred_on", LocalDate.now().toString());
        call(reader, "remember", evidence, true);
        JSONObject writer = run("start", "desktop", false, "write", true);
        request(writer, key, "tools/list", new JSONObject(), 401);
        check(request(writer, writer.getString("token"), "tools/list", new JSONObject(), 200)
            .getJSONArray("tools").length() == 2, "writer tool list");
        JSONObject saved = call(writer, "remember", evidence, false);
        check(saved.getBoolean("created") != restart, "fresh write vs persisted deduplication");
        JSONObject retry = call(writer, "remember", evidence, false);
        check(!retry.getBoolean("created") && retry.getString("id").equals(saved.getString("id")), "write retry");
        JSONArray hits = call(writer, "recall", Engine.obj("query", TOPIC), false).getJSONArray("evidence");
        check(hits.length() == 1 && hits.getJSONObject(0).getString("id").equals(saved.getString("id")), "visible evidence");
        call(writer, "task_open", new JSONObject(), true);
        JSONObject taskWriter=run("start","desktop",false,"write",true,"tasks",true);
        request(taskWriter,writer.getString("token"),"tools/list",new JSONObject(),401);
        check(request(taskWriter,taskWriter.getString("token"),"tools/list",new JSONObject(),200)
            .getJSONArray("tools").length()==10,"task tool list");
        JSONObject plan=Engine.obj("request_id",(restart?"10000000-0000-4000-8000-000000000002":"10000000-0000-4000-8000-000000000001"),"title","Synthetic new project",
            "goal","Practice one sample","occurred_on",LocalDate.now().toString(),
            "milestones",new JSONArray().put(Engine.obj("title","Practice","body","One trial","milestone_state","active")));
        JSONObject made=call(taskWriter,"task_create",plan,false);
        String id=made.getString("task_id");
        check(made.getBoolean("created")&&!call(taskWriter,"task_create",plan,false).getBoolean("created"),"task create retry");
        JSONObject phases=call(taskWriter,"task_milestones",Engine.obj("task_id",id),false);
        String mid=phases.getJSONArray("entries").getJSONObject(0).getString("id");
        JSONObject update=Engine.obj("task_id",id,"entry_id",mid,"expected_stamp",phases.getString("stamp"),"milestone_state","done");
        call(taskWriter,"task_set_milestone",update,true);
        call(taskWriter,"task_set_milestone",update.put("evidence","Confirmed actual sample"),false);
        check(call(taskWriter,"task_open",Engine.obj("task_id",id),false).getJSONArray("entries").getJSONObject(0)
            .getString("milestone_state").equals("done"),"actual task milestone");
        check(run("taskRemove","id",id,"stamp",run("cloudTasks").getString("stamp")).getBoolean("ok"),"test cleanup");

        check(run("stop").getBoolean("ok"), "listener stop");
        if (restart) {
            JSONObject current = run("cloudTasks");
            check(run("taskRemove", "id", TASK, "stamp", current.getString("stamp")).getBoolean("ok"), "task remove");
            check(run("cloudTasks").getJSONArray("rows").length() == 0, "entry cascade");
        }
    }
}
