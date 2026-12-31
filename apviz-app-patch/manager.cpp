#include "manager.h"

#include "zip.h"

#include "common/log.h"

#include <algorithm>
#include <set>
#include <sys/stat.h>
#include <sys/resource.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>
#include <unistd.h>

namespace models {

using carplay::now_ms;

namespace {
constexpr const char* kTag = "models";
constexpr int64_t kSpare = 150ll << 20; // left free on the car's disk

std::string megabytes(int64_t n) {
    char b[32];
    std::snprintf(b, sizeof(b), "%.1f MB", static_cast<double>(n) / 1048576.0);
    return b;
}
bool has(const std::vector<std::string>& v, const std::string& s) { return std::find(v.begin(), v.end(), s) != v.end(); }
int64_t free_space(const std::string& path) {
    struct statvfs s{};
    return ::statvfs(path.c_str(), &s) == 0 ? static_cast<int64_t>(s.f_bavail) * static_cast<int64_t>(s.f_frsize) : 0;
}
std::string folder(std::string key) {
    std::replace(key.begin(), key.end(), '/', '.');
    return key;
}
std::string picture_name(const ModelFile& f) { return f.sha256.substr(0, 20) + ".jpg"; }
bool good_picture(const std::string& dir, const ModelFile& f) { return file_size(dir + "/" + picture_name(f)) == f.size; }
} // namespace

Manager::Manager(ManagerConfig cfg) : cfg_(std::move(cfg)), car_(cfg_.car) {
    for (const char* d : {"state", "catalog", "models", "packs", "pictures"}) make_dirs(dir(d));
    remove_tree(dir("tmp"));
    make_dirs(dir("tmp"));
    load_sources();
    load_installed();
    Json s;
    Json::parse(read_file(dir("state/state.json")), s);
    active_key_ = s["active"].str();
    active_content_ = s["content"].str();
    active_base_ = s["base"].str();
    pending_ = s["pending"].str();
    fullscreen_ = s["fullscreen_ui"].flag(false);
    vehicle_ = {s["car"].str(), s["wheel"].str()};
    touch();
}

Manager::~Manager() { stop(); }

void Manager::start() {
    push({Job::Kind::None, "", false});
    thread_ = std::thread([this] { work(); });
    {
        std::lock_guard<std::mutex> lk(watch_mu_);
        fullscreen_refresh_ = true;
    }
    watch_thread_ = std::thread([this] { watch(); });
}

void Manager::stop() {
    stop_ = true;
    cancel_ = true;
    wake_.notify_all();
    watch_wake_.notify_all();
    if (thread_.joinable()) thread_.join();
    if (watch_thread_.joinable()) watch_thread_.join();
}

Snapshot Manager::snapshot() const {
    std::lock_guard<std::mutex> lk(mu_);
    return shown_;
}

// --- What the page asks for ---

void Manager::push(Order o) {
    std::lock_guard<std::mutex> lk(mu_);
    const auto same = [&](const Order& x) { return x.kind == o.kind && x.key == o.key && x.flag == o.flag; };
    if (std::any_of(orders_.begin(), orders_.end(), same)) return;
    // What the user waits for goes before checks and pictures, and does not wait for pictures.
    const auto urgent = [](Job::Kind k) { return k == Job::Kind::Download || k == Job::Kind::Switch || k == Job::Kind::Factory; };
    auto at = orders_.end();
    if (urgent(o.kind)) {
        at = std::find_if(orders_.begin(), orders_.end(), [&](const Order& x) { return x.kind == Job::Kind::Check || x.kind == Job::Kind::Pictures; });
        if (job_.kind == Job::Kind::Pictures) cancel_ = true;
    }
    orders_.insert(at, std::move(o));
    touch();
    wake_.notify_all();
}
Job Manager::shown_job() const {
    if (job_.kind == Job::Kind::None || job_.kind == Job::Kind::Check || job_.kind == Job::Kind::Pictures) {
        for (const auto& o : orders_) if (o.kind == Job::Kind::Download || o.kind == Job::Kind::Switch || o.kind == Job::Kind::Factory) return {o.kind, o.key, "马上开始…", -1};
    }
    return job_;
}
void Manager::check(bool even_if_recent) {
    {
        std::lock_guard<std::mutex> lk(mu_);
        if (!even_if_recent && checked_at_ && now_ms() - checked_at_ < cfg_.check_every_ms) return;
    }
    push({Job::Kind::Check, "", even_if_recent});
}
void Manager::download(const std::string& key) { push({Job::Kind::Download, key}); }
void Manager::pictures(const std::string& key) { push({Job::Kind::Pictures, key}); }
void Manager::use(const std::string& key) { push({Job::Kind::Switch, key}); }
void Manager::use_factory() { push({Job::Kind::Factory, ""}); }
void Manager::cancel() {
    std::lock_guard<std::mutex> lk(mu_);
    if (job_.kind == Job::Kind::Download) cancel_ = true;
}
bool Manager::idle() const {
    std::lock_guard<std::mutex> lk(mu_);
    return orders_.empty() && !busy_;
}
void Manager::dismiss_message() {
    std::lock_guard<std::mutex> lk(mu_);
    message_.clear();
    touch();
}

void Manager::set_car(const std::string& car) {
    if (car != "MODEL_3" && car != "MODEL_Y") return;
    {
        std::lock_guard<std::mutex> lk(mu_);
        if (vehicle_.car == car) return;
        vehicle_.car = car;
        save_state();
        LOGI(kTag, "car selection: %s", car.c_str());
        touch();
    }
    say(std::string("已选择 ") + (car == "MODEL_3" ? "特斯拉 Model 3" : "特斯拉 Model Y") + " 车型分类", false);
    push({Job::Kind::Check, "", true});
}

void Manager::set_fullscreen(bool on) {
    {
        std::lock_guard<std::mutex> lk(mu_);
        if (fullscreen_ == on || fullscreen_kind_ == Fullscreen::Unsupported) return;
        fullscreen_ = on;
        save_state();
        touch();
    }
    {
        std::lock_guard<std::mutex> lk(watch_mu_);
        fullscreen_req_ = on ? 1 : 0;
    }
    LOGI(kTag, "fullscreen UI switch: %s", on ? "on" : "off");
    watch_wake_.notify_all();
}

void Manager::refresh_fullscreen() {
    {
        std::lock_guard<std::mutex> lk(watch_mu_);
        fullscreen_refresh_ = true;
    }
    watch_wake_.notify_all();
}

void Manager::watch() {
    while (!stop_) {
        int req = -1;
        bool refresh = false;
        {
            std::unique_lock<std::mutex> lk(watch_mu_);
            watch_wake_.wait(lk, [&] { return stop_.load() || fullscreen_req_ >= 0 || fullscreen_refresh_; });
            if (stop_) break;
            req = fullscreen_req_;
            fullscreen_req_ = -1;
            refresh = fullscreen_refresh_;
            fullscreen_refresh_ = false;
        }
        const Fullscreen kind = car_.fullscreen_kind();
        bool fs_on = false;
        {
            std::lock_guard<std::mutex> lk(mu_);
            fs_on = fullscreen_;
            if (fullscreen_kind_ != kind) {
                fullscreen_kind_ = kind;
                touch();
            }
        }
        if (kind == Fullscreen::Unsupported) continue;
        const bool opens = kind == Fullscreen::Opens; // the other version has nothing that could be asked to
        if (req >= 0) {
            const bool on = req == 1;
            if (on) {
                if (!car_.set_fullscreen_unlock(true)) {
                    {
                        std::lock_guard<std::mutex> lk(mu_);
                        fullscreen_ = false;
                        save_state();
                    }
                    say("没能开启全屏 UI，请稍后再试", true);
                    continue;
                }
                if (opens) car_.set_fullscreen(true);
                else LOGI(kTag, "allowed; it does not open by itself in this version, the user has to drag it");
            } else {
                if (opens) car_.set_fullscreen(false);
                car_.set_fullscreen_unlock(false);
            }
        } else if (refresh) {
            car_.set_fullscreen_unlock(fs_on);
        }
    }
}

void Manager::remove(const std::string& key) {
    std::lock_guard<std::mutex> lk(mu_);
    // Not while it is on screen or about to be.
    if (key == active_key_ || key == pending_ || job_.key == key) return;
    for (size_t i = 0; i < installed_.size(); ++i) {
        if (installed_[i].key != key) continue;
        remove_tree(dir("models/") + folder(key));
        for (const auto& p : list_dir(dir("packs"))) if (p.rfind(installed_[i].content, 0) == 0) ::unlink((dir("packs/") + p).c_str());
        installed_.erase(installed_.begin() + static_cast<long>(i));
        LOGI(kTag, "%s removed", key.c_str());
        break;
    }
    touch();
}

bool Manager::add_source(const std::string& link, std::string& error) {
    Source s;
    if (!Repo::parse(link, s.repo, error)) return false;
    std::string id;
    {
        std::lock_guard<std::mutex> lk(mu_);
        id = s.repo.id();
        for (const auto& x : sources_) if (x.repo.id() == id) { error = "已经订阅了这个仓库"; return false; }
        sources_.push_back(std::move(s));
        if (!save_sources()) { sources_.pop_back(); error = "没能保存"; return false; }
        touch();
    }
    push({Job::Kind::Check, id, true});
    return true;
}

void Manager::enable_source(const std::string& id, bool on) {
    {
        std::lock_guard<std::mutex> lk(mu_);
        for (auto& s : sources_) if (s.repo.id() == id) s.enabled = on;
        save_sources();
        touch();
    }
    if (on) push({Job::Kind::Check, id, true});
}

void Manager::remove_source(const std::string& id) {
    std::lock_guard<std::mutex> lk(mu_);
    for (size_t i = 0; i < sources_.size(); ++i) {
        if (sources_[i].repo.id() != id || sources_[i].builtin) continue;
        ::unlink((dir("catalog/") + id + ".json").c_str());
        sources_.erase(sources_.begin() + static_cast<long>(i));
        break;
    }
    save_sources();
    touch();
}

void Manager::reload() {
    {
        std::lock_guard<std::mutex> lk(mu_);
        load_sources();
        touch();
    }
    push({Job::Kind::Check, "", true});
}

// --- Files ---

void Manager::load_sources() {
    sources_.clear();
    Json j;
    Json::parse(read_file(dir("state/sources.json")), j);
    std::string error;
    Source b;
    if (Repo::parse(cfg_.builtin, b.repo, error)) { b.builtin = true; sources_.push_back(b); }
    for (const auto& x : j["sources"].items()) {
        Source s;
        if (!Repo::parse(x["link"].str(), s.repo, error)) { LOGW(kTag, "repository %s: %s", x["link"].str().c_str(), error.c_str()); continue; }
        s.enabled = x["enabled"].flag(true);
        const auto old = std::find_if(sources_.begin(), sources_.end(), [&](const Source& o) { return o.repo.id() == s.repo.id(); });
        if (old != sources_.end()) old->enabled = s.enabled;
        else sources_.push_back(s);
    }
    for (auto& s : sources_) { // what it offered the last time
        Json c;
        if (!Json::parse(read_file(dir("catalog/") + s.repo.id() + ".json"), c)) continue;
        s.known = parse_manifest(c["manifest"].str(), s.models, error);
        if (s.known) s.commit = c["commit"].str();
    }
}

bool Manager::save_sources() const {
    Json a = Json::array(), j = Json::object();
    for (const auto& s : sources_) {
        Json x = Json::object();
        x.set("link", s.repo.link()).set("enabled", s.enabled);
        a.push(x);
    }
    j.set("sources", a);
    return write_file(dir("state/sources.json"), j.dump());
}

void Manager::load_installed() {
    installed_.clear();
    for (const auto& d : list_dir(dir("models"))) {
        const std::string at = dir("models/") + d;
        Json j;
        Installed m;
        std::string error;
        if (Json::parse(read_file(at + "/model.json"), j) && Model::parse(j["model"], m.model, error) && exists(at + "/files.zip")) {
            m.key = j["key"].str();
            m.source = j["source"].str();
            m.commit = j["commit"].str();
            m.content = m.model.content();
            if (folder(m.key) == d) { installed_.push_back(m); continue; }
        }
        LOGW(kTag, "unusable: %s", at.c_str());
        remove_tree(at);
    }
}

bool Manager::save_state() const {
    Json j = Json::object();
    j.set("active", active_key_).set("content", active_content_).set("base", active_base_).set("pending", pending_).set("car", vehicle_.car).set("wheel", vehicle_.wheel)
     .set("fullscreen_ui", fullscreen_);
    return write_file(dir("state/state.json"), j.dump());
}

// --- Views; mu_ is held ---

Manager::Installed* Manager::installed(const std::string& key) {
    for (auto& m : installed_) if (m.key == key) return &m;
    return nullptr;
}

const Model* Manager::offered(const std::string& key, const Source** src) const {
    for (const auto& s : sources_) {
        if (!s.enabled) continue;
        for (const auto& m : s.models) {
            if (s.repo.id() + "/" + m.id != key) continue;
            if (src) *src = &s;
            return &m;
        }
    }
    return nullptr;
}

std::string Manager::unfit(const Model& m) const {
    if (!car_ready_ || base_sha_.empty()) return "读不到车机的原厂模型包";
    if (!m.cars.empty() && !vehicle_.car.empty() && !has(m.cars, vehicle_.car)) return "不适用于这个车型";
    if (!m.wheels.empty() && !vehicle_.wheel.empty() && !has(m.wheels, vehicle_.wheel)) return "不适用于当前的轮毂（" + vehicle_.wheel + "）";
    // Whether it goes together with this version of the car's software is asked of the files, not of the version.
    const auto there = [&](const std::string& f) { // Godot packs some of them under another name
        return base_names_.count(f) || base_names_.count(f + ".import") || base_names_.count(f + ".remap") || base_names_.count(f + "c");
    };
    // ARC 10 离线包自带完整 Ego 资源，不依赖原厂车机版本的脚本与同名文件；
    // 车型分类（requires.cars）过滤仍然保留，不适配的车型照样标注且不可选。
    const bool arc10_offline = m.id.rfind("arc3", 0) == 0 || m.id.rfind("arcy", 0) == 0;
    if (!arc10_offline) {
        if (!std::all_of(m.needs.begin(), m.needs.end(), there)) return "车机当前的系统版本里缺少这个模型要用的文件";
        if (std::none_of(m.files.begin(), m.files.end(), [&](const ModelFile& f) { return base_names_.count(f.path) != 0; })) return "和车机当前的系统版本对不上";
    }
    return "";
}

bool Manager::tested(const Model& m) const { return has(m.bases, base_sha_); }

void Manager::touch() {
    Snapshot s;
    const auto fill = [&](ModelView& v, const Model& m, const Model& pics) {
        v.name = m.name;
        v.version = m.version;
        v.author = m.author;
        v.text = m.text;
        v.scripts = m.scripts;
        v.download = m.download;
        v.unfit = unfit(m);
        v.untested = v.unfit.empty() && !tested(m);
        const std::string d = picture_dir(pics);
        const int n = static_cast<int>(pics.spin.size());
        std::vector<int> there;
        for (int i = 0; i < n; ++i) if (good_picture(d, pics.spin[static_cast<size_t>(i)])) there.push_back(i);
        v.pictures = static_cast<int>(there.size()) == n;
        v.have = static_cast<int>(there.size());
        v.total = n + static_cast<int>(pics.shots.size());
        for (int i = 0; i < n && !there.empty(); ++i) {
            const auto far = [&](int k) { const int x = std::abs(k - i); return std::min(x, n - x); };
            const int k = *std::min_element(there.begin(), there.end(), [&](int a, int b) { return far(a) < far(b); });
            v.spin.push_back(d + "/" + picture_name(pics.spin[static_cast<size_t>(k)]));
        }
        for (const auto& x : pics.shots) {
            if (good_picture(d, x.file)) { v.shots.emplace_back(x.title, d + "/" + picture_name(x.file)); ++v.have; }
            else v.pictures = false;
        }
        if (!v.spin.empty()) v.cover = v.spin[0];
        else if (!v.shots.empty()) v.cover = v.shots[0].second;
    };
    for (const auto& m : installed_) {
        ModelView v;
        v.key = m.key;
        v.state = ModelView::State::Downloaded;
        const Model* o = offered(m.key, nullptr);
        fill(v, m.model, o && o->content() == m.content ? *o : m.model); // there may be better pictures of the same one
        Repo r;
        std::string error;
        v.source = Repo::parse(m.source, r, error) ? r.title() : m.source;
        if (o && o->content() != m.content) {
            v.state = ModelView::State::Update;
            v.new_version = o->version;
            v.news = o->news;
        }
        v.active = covered_ && m.key == active_key_;
        v.stale = v.active && m.content != active_content_;
        s.models.push_back(v);
    }
    for (const auto& src : sources_) {
        SourceView x;
        x.id = src.repo.id();
        x.link = src.repo.link();
        x.title = src.repo.title();
        x.builtin = src.builtin;
        x.enabled = src.enabled;
        x.count = static_cast<int>(src.models.size());
        x.trouble = src.enabled && !src.error.empty();
        x.status = !src.enabled ? "已停用" : !src.error.empty() ? src.error : src.known ? std::to_string(x.count) + " 个模型" : job_.kind == Job::Kind::Check ? "正在检查…" : "还没有检查";
        s.sources.push_back(x);
        if (!src.enabled) continue;
        for (const auto& m : src.models) {
            const std::string key = x.id + "/" + m.id;
            if (installed(key)) continue;
            ModelView v;
            v.key = key;
            fill(v, m, m);
            v.download = 0; // it comes with all the others of its repository
            for (const auto& x : src.models) v.download += x.download;
            v.source = x.title;
            s.models.push_back(v);
        }
    }
    s.job = shown_job();
    s.message = message_;
    s.message_bad = message_bad_;
    s.message_id = message_id_;
    s.factory_active = !covered_;
    s.foreign = covered_ && active_key_.empty();
    s.fullscreen = fullscreen_;
    s.fullscreen_kind = fullscreen_kind_;
    s.vehicle = vehicle_;
    s.version = ++version_;
    shown_ = std::move(s);
}

void Manager::step(const std::string& text, double progress) {
    std::lock_guard<std::mutex> lk(mu_);
    if (job_.text == text && std::abs(job_.progress - progress) < 0.01) return;
    job_.text = text;
    job_.progress = progress;
    shown_.job = shown_job(); // the rest did not change
    shown_.version = ++version_;
}

void Manager::say(const std::string& text, bool bad) {
    LOGI(kTag, "%s%s", bad ? "PROBLEM: " : "", text.c_str());
    std::lock_guard<std::mutex> lk(mu_);
    message_ = text;
    message_bad_ = bad;
    ++message_id_;
    touch();
}

// --- The thread ---

void Manager::work() {
    ::setpriority(PRIO_PROCESS, static_cast<id_t>(::syscall(SYS_gettid)), 5); // the page goes first
    while (!stop_) {
        Order o;
        {
            std::unique_lock<std::mutex> lk(mu_);
            wake_.wait(lk, [&] { return stop_ || !orders_.empty(); });
            if (stop_) break;
            o = orders_.front();
            busy_ = true;
            orders_.pop_front();
            cancel_ = false;
            if (stop_) cancel_ = true; // stop() came in between
            job_ = {o.kind, o.key, "", -1};
            touch();
        }
        switch (o.kind) {
            case Job::Kind::None: do_start(); break;
            case Job::Kind::Check: do_check(o.key); if (o.key.empty()) clean_up(); break;
            case Job::Kind::Download: do_download(o.key); break;
            case Job::Kind::Pictures:
                do_pictures(o.key);
                if (cancel_ && !stop_) push(o); // something more important came; go on later
                break;
            case Job::Kind::Switch: do_switch(o.key); break;
            case Job::Kind::Factory: if (confirm_parked()) do_factory("", false); break;
        }
        std::lock_guard<std::mutex> lk(mu_);
        job_ = {};
        busy_ = false;
        touch();
    }
}

void Manager::do_start() {
    const bool ready = car_.prepare();
    const std::string sha = ready ? sha256_file(car_.factory()) : "";
    std::set<std::string> names;
    if (Zip z; ready && z.open(car_.factory())) for (const auto& e : z.entries()) names.insert(e.name);
    const Vehicle seen = car_.vehicle();
    std::string key, content, pending;
    bool covered = false;
    {
        std::lock_guard<std::mutex> lk(mu_);
        car_ready_ = ready;
        base_sha_ = sha;
        base_names_ = std::move(names);
        if (vehicle_.car.empty() && !seen.car.empty()) vehicle_.car = seen.car; // 用户在 App 内选的车型优先，重启 UI 不回弹
        if (!seen.wheel.empty()) vehicle_.wheel = seen.wheel;
        covered = covered_ = ready && car_.covered();
        key = active_key_;
        content = active_content_;
        pending = pending_;
        save_state();
        touch();
    }
    LOGI(kTag, "car %s, wheels %s, own package %.12s, %s", vehicle_.car.c_str(), vehicle_.wheel.c_str(), sha.c_str(), covered ? "covered" : "shown");
    if (!ready) return;
    if (!pending.empty()) { // it ended in the middle of a switch: something was wrong with that model
        if (covered) {
            do_factory("上次切换没有完成，已换回原厂模型", true);
        } else {
            std::lock_guard<std::mutex> lk(mu_);
            pending_ = active_key_ = active_content_ = "";
            save_state();
        }
        return;
    }
    const std::string pack = dir("packs/") + content + "-" + sha.substr(0, 8) + ".zip";
    if (covered) {
        if (key.empty() || car_.shows(pack)) return;
        std::lock_guard<std::mutex> lk(mu_); // somebody else has mounted another one
        active_key_ = active_content_ = "";
        save_state();
        touch();
        return;
    }
    if (key.empty()) return;
    // The car was restarted: put the chosen one back as soon as it is parked.
    while (!stop_ && car_.gear() == Gear::Other) ::usleep(1000000);
    if (stop_) return;
    bool there = false, asked = true;
    std::string name;
    {
        std::lock_guard<std::mutex> lk(mu_);
        const Installed* m = installed(key);
        there = m && unfit(m->model).empty();
        if (there && !tested(m->model) && active_base_ != base_sha_) { // the car was updated: nobody has agreed to try it with this one
            there = asked = false;
            name = m->model.name;
        }
        job_.kind = Job::Kind::Switch;
        job_.key = key;
        if (!there) { active_key_ = active_content_ = ""; save_state(); }
        touch();
    }
    if (there) do_switch(key);
    else if (!asked) say("车机系统更新了，" + name + " 没有在新版本上测试过。要继续使用，请重新选择它", true);
    else say("之前使用的模型不适配车机当前的系统版本，已停用", true);
}

void Manager::do_check(const std::string& only) {
    struct Todo { std::string id, commit; Repo repo; bool known; };
    std::vector<Todo> todo;
    {
        std::lock_guard<std::mutex> lk(mu_);
        for (const auto& s : sources_) if (s.enabled && (only.empty() || s.repo.id() == only)) todo.push_back({s.repo.id(), s.commit, s.repo, s.known});
    }
    const Fetch fetch(cfg_.curl);
    const std::string refs = dir("tmp/refs"), file = dir("tmp/apviz.json");
    int bad = 0, updates = 0;
    for (const auto& t : todo) {
        step("正在检查 " + t.repo.title());
        const std::string host = t.repo.base.substr(8, t.repo.base.find('/', 8) - 8);
        std::string error, commit, text;
        std::vector<Model> got;
        bool drop = false;
        Fetch::Result r = Fetch::Result::Ok;
        const auto offline = [&] { return r == Fetch::Result::Broken ? "车机上的下载工具不能用" : "连不上 " + host + "，稍后再试"; };
        r = fetch.first(t.repo.commit_urls(), refs, 32 << 20, cancel_);
        if (r == Fetch::Result::Cancelled) return;
        if (r == Fetch::Result::NotFound) { error = t.repo.ref.empty() ? "找不到这个仓库，或者它不是公开的" : "找不到这个仓库或 " + t.repo.ref + "，或者它不是公开的"; drop = true; }
        else if (r != Fetch::Result::Ok) error = offline();
        else if ((commit = find_commit(read_file(refs), t.repo.ref)).empty()) { error = t.repo.ref.empty() ? "仓库是空的" : "仓库里没有 " + t.repo.ref; drop = true; }
        const bool same = error.empty() && t.known && commit == t.commit;
        if (error.empty() && !same) {
            r = fetch.first(t.repo.manifest_urls(commit, "apviz.json"), file, 4 << 20, cancel_);
            if (r == Fetch::Result::Cancelled) return;
            if (r == Fetch::Result::NotFound) { error = "不是可用的模型仓库（没有 apviz.json）"; drop = true; }
            else if (r != Fetch::Result::Ok) error = offline();
            else if (!parse_manifest(text = read_file(file), got, error)) drop = true;
        }
        ::unlink(refs.c_str());
        ::unlink(file.c_str());
        if (!error.empty()) { ++bad; LOGW(kTag, "%s: %s", t.repo.title().c_str(), error.c_str()); }
        {
            std::lock_guard<std::mutex> lk(mu_);
            const auto s = std::find_if(sources_.begin(), sources_.end(), [&](const Source& x) { return x.repo.id() == t.id; });
            if (s == sources_.end()) continue; // removed meanwhile
            s->error = error;
            if (drop) { s->models.clear(); s->known = false; s->commit.clear(); }
            else if (error.empty() && !same) {
                s->models = got;
                s->known = true;
                s->commit = commit;
                Json c = Json::object();
                c.set("commit", commit).set("manifest", text);
                write_file(dir("catalog/") + t.id + ".json", c.dump());
            }
            got = s->models;
            if (drop) ::unlink((dir("catalog/") + t.id + ".json").c_str());
            touch();
        }
        if (error.empty()) for (const auto& m : got) get_pictures(t.repo, commit, m, false);
    }
    int more = cfg_.prefetch;
    for (const auto& m : snapshot().models) if (!m.pictures && more-- > 0) pictures(m.key); // gives way to all the rest
    std::lock_guard<std::mutex> lk(mu_);
    if (only.empty() && !bad) checked_at_ = now_ms();
    touch();
    for (const auto& m : shown_.models) updates += m.state == ModelView::State::Update;
    LOGI(kTag, "%zu repositories checked, %d with problems, %d updates", todo.size(), bad, updates);
}

bool Manager::get_pictures(const Repo& r, const std::string& commit, const Model& m, bool all) {
    const std::string d = picture_dir(m);
    std::vector<const ModelFile*> want;
    // From coarse to fine: it can be turned soon.
    for (const size_t step : {6, 3, 1}) for (size_t i = 0; i < m.spin.size(); i += step) if (std::find(want.begin(), want.end(), &m.spin[i]) == want.end()) want.push_back(&m.spin[i]);
    for (const auto& s : m.shots) want.push_back(&s.file);
    if (!all && want.size() > 1) want.resize(1);
    want.erase(std::remove_if(want.begin(), want.end(), [&](const ModelFile* f) { return good_picture(d, *f); }), want.end());
    if (want.empty()) return true;
    make_dirs(d);
    std::vector<Fetch::Item> items;
    std::set<std::string> names;
    for (const auto* f : want) if (names.insert(picture_name(*f)).second) items.push_back({r.file_urls(commit, f->path), d + "/" + picture_name(*f) + ".part", f->size, f->size});
    // The first one shows which address is the better one now.
    if (items.size() > 1 && items[0].urls.size() > 1) {
        size_t better = 0;
        if (Fetch(cfg_.curl).first(items[0].urls, d + "/first", items[0].max, cancel_, &better) == Fetch::Result::Ok) {
            for (auto& i : items) std::rotate(i.urls.begin(), i.urls.begin() + static_cast<long>(better), i.urls.end());
        }
        ::unlink((d + "/first").c_str());
    }
    // Each one is shown as soon as it is complete.
    std::set<const ModelFile*> looked;
    uint64_t told = 0;
    const auto take = [&](int64_t) {
        bool more = false;
        for (const auto* f : want) {
            const std::string p = d + "/" + picture_name(*f), part = p + ".part";
            if (looked.count(f) || file_size(part) != f->size) continue;
            looked.insert(f);
            if (sha256_file(part) == f->sha256 && (exists(p) || ::link(part.c_str(), p.c_str()) == 0)) more = true;
        }
        if (!more || (now_ms() - told < 250 && looked.size() < want.size())) return;
        told = now_ms();
        std::lock_guard<std::mutex> lk(mu_);
        touch();
    };
    bool good = Fetch(cfg_.curl).get(items, cancel_, take) == Fetch::Result::Ok;
    take(0);
    for (const auto* f : want) {
        good = good && good_picture(d, *f);
        ::unlink((d + "/" + picture_name(*f) + ".part").c_str());
    }
    std::lock_guard<std::mutex> lk(mu_);
    touch();
    return good;
}

void Manager::do_pictures(const std::string& key) {
    Model m;
    Repo r;
    std::string commit, error;
    {
        std::lock_guard<std::mutex> lk(mu_);
        const Source* s = nullptr;
        const Installed* i = installed(key);
        const Model* o = offered(key, &s);
        if (i && !(o && o->content() == i->content)) {
            m = i->model;
            commit = i->commit;
            if (!Repo::parse(i->source, r, error)) return;
        } else if (o) {
            m = *o;
            r = s->repo;
            commit = s->commit;
        } else {
            return;
        }
    }
    step("正在下载预览图");
    get_pictures(r, commit, m, true);
}

void Manager::do_download(const std::string& key) {
    int64_t all = 0;
    Model m;
    Repo r;
    std::string commit;
    {
        std::lock_guard<std::mutex> lk(mu_);
        const Source* s = nullptr;
        const Model* o = offered(key, &s);
        if (!o) return;
        m = *o;
        r = s->repo;
        commit = s->commit;
        for (const auto& x : s->models) all += x.download; // the archive has all of them
    }
    const std::string part = dir("tmp/archive.zip"), fresh = dir("tmp/model"), home = dir("models/") + folder(key);
    const auto fail = [&](const std::string& why) {
        ::unlink(part.c_str());
        remove_tree(fresh);
        say(m.name + " 没有下载成功：" + why, true);
    };
    if (free_space(cfg_.home) < m.size * 2 + kSpare) return fail("车机空间不足");
    step("正在下载");
    const Fetch::Result got = Fetch(cfg_.curl).get({{r.archive_urls(commit), part, 300 << 20}}, cancel_, [&](int64_t n) { step("正在下载　" + megabytes(all > 0 ? std::min(n, all) : n) + (all > 0 ? " / " + megabytes(all) : ""), all > 0 ? std::min(0.97, static_cast<double>(n) / static_cast<double>(all)) : -1); });
    if (got == Fetch::Result::Cancelled) {
        ::unlink(part.c_str());
        if (!stop_) say("已取消下载");
        return;
    }
    if (got != Fetch::Result::Ok) return fail(got == Fetch::Result::NotFound ? "仓库里已经没有这个版本" : got == Fetch::Result::Broken ? "车机上的下载工具不能用" : "网络不通，稍后再试");
    step("正在校验");
    Zip z;
    if (!z.open(part) || z.entries().empty()) return fail("文件不完整");
    // Archives have everything in one folder named after the repository.
    const std::string top = z.entries()[0].name.substr(0, z.entries()[0].name.find('/') + 1);
    std::vector<ZipMember> members;
    for (size_t i = 0; i < m.files.size(); ++i) {
        const ModelFile& f = m.files[i];
        const Zip::Entry* e = z.find(top + (m.root.empty() ? "" : m.root + "/") + f.path);
        if (!e || e->size != f.size || z.sha256(*e) != f.sha256) {
            LOGE(kTag, "not as announced: %s", f.path.c_str());
            return fail("文件与清单不符（" + f.path.substr(f.path.rfind('/') + 1) + "）");
        }
        members.push_back({f.path, &z, *e});
        step("正在校验", static_cast<double>(i + 1) / static_cast<double>(m.files.size()));
    }
    const std::string pics = picture_dir(m);
    make_dirs(pics);
    std::vector<ModelFile> pictures = m.spin;
    for (const auto& s : m.shots) pictures.push_back(s.file);
    for (const auto& f : pictures) {
        std::string data;
        const Zip::Entry* e = z.find(top + f.path);
        if (!good_picture(pics, f) && e && e->size == f.size && z.unpack(*e, data) && sha256(data) == f.sha256) write_file(pics + "/" + picture_name(f), data);
    }
    remove_tree(fresh);
    make_dirs(fresh);
    Json j = Json::object();
    j.set("key", key).set("source", r.link()).set("commit", commit).set("model", m.json());
    if (!write_zip(fresh + "/files.zip", members) || !write_file(fresh + "/model.json", j.dump())) return fail("没能写入车机");
    ::unlink(part.c_str());
    bool active = false, kept = true;
    {
        std::lock_guard<std::mutex> lk(mu_);
        remove_tree(home);
        if (::rename(fresh.c_str(), home.c_str()) != 0) {
            kept = false;
            LOGE(kTag, "cannot keep it in %s", home.c_str());
        }
        load_installed();
        active = covered_ && key == active_key_;
        touch();
    }
    if (!kept) return fail("没能写入车机");
    say(m.name + " " + m.version + " 已下载" + (active ? "，再点一次“使用”就会换上" : ""));
}

bool Manager::confirm_parked() {
    if (car_.gear() != Gear::Other) return true; // not known: the user was asked
    say("请先挂入 P 挡再切换模型", true);
    return false;
}

bool Manager::build(const Installed& m, std::string& pack, std::string& error) {
    pack = dir("packs/") + m.content + "-" + base_sha_.substr(0, 8) + ".zip";
    const std::string sum = pack + ".sha256", part = dir("tmp/pack.zip");
    if (exists(pack) && sha256_file(pack) == read_file(sum)) return true;
    const std::string base = car_.factory(), files = dir("models/") + folder(m.key) + "/files.zip";
    if (free_space(cfg_.home) < file_size(base) + file_size(files) + kSpare) {
        for (const auto& p : list_dir(dir("packs"))) if (!car_.shows(dir("packs/") + p)) ::unlink((dir("packs/") + p).c_str()); // can be made again
        if (free_space(cfg_.home) < file_size(base) + file_size(files) + kSpare) { error = "车机空间不足"; return false; }
    }
    const std::string sha = overlay_zip(base, files, part, [&](double p) { step("正在生成模型包", p * 0.9); });
    // Read it back before the car gets it.
    Zip b, z;
    bool good = !sha.empty() && sha256_file(part) == sha && b.open(base) && z.open(part);
    size_t added = 0;
    for (const auto& f : m.model.files) {
        if (!good) break;
        const Zip::Entry* e = z.find(f.path);
        good = e && z.sha256(*e) == f.sha256;
        added += b.find(f.path) == nullptr;
    }
    good = good && z.entries().size() == b.entries().size() + added;
    if (!good || ::rename(part.c_str(), pack.c_str()) != 0 || !write_file(sum, sha)) {
        ::unlink(part.c_str());
        ::unlink(pack.c_str());
        error = "模型包没能生成";
        return false;
    }
    LOGI(kTag, "package for %s made: %.12s, %zu files changed, %zu new", m.key.c_str(), sha.c_str(), m.model.files.size() - added, added);
    return true;
}

void Manager::do_switch(const std::string& key) {
    Installed m;
    std::string no;
    {
        std::lock_guard<std::mutex> lk(mu_);
        const Installed* i = installed(key);
        if (!i) return;
        m = *i;
        no = unfit(m.model);
    }
    if (!no.empty()) return say(m.model.name + "：" + no, true);
    if (!confirm_parked()) return;
    step("正在生成模型包", 0);
    std::string pack, error;
    if (!build(m, pack, error)) return say(m.model.name + " 没有换上：" + error, true);
    std::vector<std::string> ours; // what the renderer says about the car's own files it also says without us
    {
        Zip b;
        b.open(car_.factory());
        for (const auto& f : m.model.files) if (!b.find(f.path)) ours.push_back(f.path);
    }
    if (!confirm_parked()) return;
    {
        std::lock_guard<std::mutex> lk(mu_);
        pending_ = key;
        if (!save_state()) { pending_.clear(); error = "没能保存状态"; }
    }
    if (!error.empty()) return say(m.model.name + " 没有换上：" + error, true);
    step("正在换上，画面会消失十几秒");
    if (!car_.cover(pack)) return do_factory(m.model.name + " 没有换上，已换回原厂模型", true);
    const std::string trouble = car_.restart(ours, [&] { return stop_.load(); }, [&] { step("屏幕关着，亮起后继续确认"); });
    if (stop_) return; // the next start finds `pending` and puts the car's own one back
    if (!trouble.empty()) return do_factory(m.model.name + " 没能正常显示，已换回原厂模型", true);
    const Vehicle seen = car_.vehicle();
    std::string before;
    {
        std::lock_guard<std::mutex> lk(mu_);
        before = active_content_;
        active_key_ = key;
        active_content_ = m.content;
        active_base_ = base_sha_;
        pending_.clear();
        covered_ = true;
        if (vehicle_.car.empty() && !seen.car.empty()) vehicle_.car = seen.car; // 用户在 App 内选的车型优先，重启 UI 不回弹
        if (!seen.wheel.empty()) vehicle_.wheel = seen.wheel;
        save_state();
    }
    for (const auto& p : list_dir(dir("packs"))) { // this one and the last one are kept, for a quick change back
        if (p.rfind(m.content, 0) != 0 && (before.empty() || p.rfind(before, 0) != 0)) ::unlink((dir("packs/") + p).c_str());
    }
    say("已换成 " + m.model.name);
}

void Manager::do_factory(const std::string& why, bool bad) {
    step("正在换回原厂模型，画面会消失十几秒");
    const bool off = car_.uncover();
    const std::string trouble = off ? car_.restart({}, [&] { return stop_.load(); }) : "still mounted";
    {
        std::lock_guard<std::mutex> lk(mu_);
        covered_ = car_.covered();
        if (off) active_key_ = active_content_ = pending_ = "";
        save_state();
    }
    if (!off) return say("没能换回原厂模型，重启车机可以恢复", true);
    if (!trouble.empty() && !stop_) return say("已换回原厂模型，但没有确认画面恢复。如果没有画面，请重启车机", true);
    say(why.empty() ? "已换回原厂模型" : why, bad);
}

void Manager::clean_up() {
    std::lock_guard<std::mutex> lk(mu_);
    std::set<std::string> keep;
    for (const auto& m : installed_) keep.insert(m.model.pictures_id());
    for (const auto& s : sources_) for (const auto& m : s.models) keep.insert(m.pictures_id());
    for (const auto& d : list_dir(dir("pictures"))) if (!keep.count(d)) remove_tree(dir("pictures/") + d);
}

} // namespace models
