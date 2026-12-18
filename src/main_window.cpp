#include "main_window.hpp"

#include <algorithm>
#include <cmath>

#include <QApplication>
#include <QCheckBox>
#include <QClipboard>
#include <QCloseEvent>
#include <QColor>
#include <QFileDialog>
#include <QFont>
#include <QGuiApplication>
#include <QHBoxLayout>
#include <QLabel>
#include <QMessageBox>
#include <QPushButton>
#include <QScreen>
#include <QSettings>
#include <QSlider>
#include <QSpinBox>
#include <QSplitter>
#include <QTextEdit>
#include <QTextCharFormat>
#include <QTextCursor>
#include <QVBoxLayout>

#include "controller.hpp"
#include "encoding.hpp"
#include "flow_layout.hpp"
#include "logging.hpp"
#include "paste.hpp"
#include "paths.hpp"
#include "text.hpp"

namespace ui {
namespace {

const char* LOGGER = "cotcher.main";

bool is_space(char32_t ch) {
    switch (ch) {
    case U' ':
    case U'\t':
    case U'\n':
    case U'\r':
    case U'\v':
    case U'\f':
    case U'\x85':
    case U'\xa0':
    case U'\x1680':
    case U'\x2028':
    case U'\x2029':
    case U'\x202f':
    case U'\x205f':
    case U'\x3000':
        return true;
    default:
        return ch >= U'\x2000' && ch <= U'\x200a';
    }
}

std::u32string strip(const std::u32string& text) {
    std::size_t begin = 0;
    std::size_t end = text.size();
    while (begin < end && is_space(text[begin])) {
        ++begin;
    }
    while (end > begin && is_space(text[end - 1])) {
        --end;
    }
    return text.substr(begin, end - begin);
}

// Tokens are ASCII word characters, so a simple ASCII fold keeps indices in
// UTF-32 code points. Qt's toLower() can change length and would shift them.
std::u32string ascii_lower(const std::u32string& text) {
    std::u32string out = text;
    for (char32_t& ch : out) {
        if (ch >= U'A' && ch <= U'Z') {
            ch += U'a' - U'A';
        }
    }
    return out;
}

QWidget* build_spin_group(const QString& label_text, QSpinBox* spinbox,
                          const QString& suffix_text = "") {
    auto* group = new QWidget();
    auto* group_layout = new QHBoxLayout(group);
    group_layout->setContentsMargins(0, 0, 0, 0);
    group_layout->setSpacing(4);
    group_layout->addWidget(new QLabel(label_text));
    group_layout->addWidget(spinbox);
    if (!suffix_text.isEmpty()) {
        group_layout->addWidget(new QLabel(suffix_text));
    }
    return group;
}

}  // namespace

MatchTask::MatchTask(MatchSignals* carrier, std::u32string text_a, std::u32string text_b,
                     double similarity_threshold, double time_threshold, int chunk_size,
                     double window_width_scale)
    : signals_(carrier),
      text_a_(std::move(text_a)),
      text_b_(std::move(text_b)),
      similarity_threshold_(similarity_threshold),
      time_threshold_(time_threshold),
      chunk_size_(chunk_size),
      window_width_scale_(window_width_scale) {
    // The pool frees the task after run() returns; deleting it from the
    // finished slot would race with the worker still unwinding run().
    setAutoDelete(true);
}

void MatchTask::run() {
    auto result = std::make_shared<MatchTaskResult>();
    try {
        result->outcome = matcher::run_match(text_a_, text_b_, similarity_threshold_,
                                             time_threshold_, chunk_size_, window_width_scale_);
    } catch (const std::exception& error) {
        logging::logf(LOGGER, logging::Level::Error, "Match failed: %s", error.what());
        result->error = error.what();
    }
    emit signals_->finished(result);
}

MainWindow::MainWindow()
    : config_(config::load_app_config()),
      similarity_threshold_(config_.matcher.similarity_threshold),
      time_threshold_(config_.matcher.time_threshold),
      chunk_size_(config_.matcher.chunk_size),
      candidate_window_width_percent_(config_.matcher.candidate_window_width_percent),
      auto_paste_enabled_(config_.ui.auto_paste_enabled),
      always_on_top_enabled_(config_.ui.always_on_top),
      match_pool_(this) {
    qRegisterMetaType<ui::MatchTaskResultPtr>();
    QSettings settings("Cotcher", "TextMatcher");
    last_directory_ = settings.value("last_directory", "").toString();
    match_debounce_timer_.setSingleShot(true);
    match_debounce_timer_.setInterval(config_.runtime.match_debounce);
    connect(&match_debounce_timer_, &QTimer::timeout, this, &MainWindow::delayed_match);
    // One match at a time, off the GUI thread; a request arriving mid-run
    // replaces the pending one instead of building a backlog.
    match_pool_.setMaxThreadCount(1);
    match_signals_ = new MatchSignals();
    connect(match_signals_, &MatchSignals::finished, this, &MainWindow::on_match_finished);
    init_ui();
    apply_always_on_top(always_on_top_enabled_);
    setup_clipboard_monitor();
}

MainWindow::~MainWindow() {
    match_pool_.waitForDone();
    delete match_signals_;
}

void MainWindow::init_ui() {
    setWindowTitle("Cotcher - Text Matcher");
    setGeometry(100, 100, config_.window.width, config_.window.height);
    setMinimumSize(config_.window.min_width, config_.window.min_height);
    move_to_desktop_right();
    auto* central_widget = new QWidget();
    setCentralWidget(central_widget);
    auto* main_layout = new QVBoxLayout(central_widget);
    main_layout->setContentsMargins(8, 8, 8, 8);
    main_layout->setSpacing(8);
    build_file_section(main_layout);
    build_parameter_section(main_layout);
    build_content_section(main_layout);
    build_status_bar(main_layout);
}

void MainWindow::build_file_section(QVBoxLayout* main_layout) {
    auto* file_layout = new QHBoxLayout();
    file_layout->setSpacing(6);
    file_path_label_ = new QLabel("Reference Text: No file selected");
    file_path_label_->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
    file_layout->addWidget(file_path_label_, 1);
    select_file_btn_ = new QPushButton("Select Reference File");
    connect(select_file_btn_, &QPushButton::clicked, this, &MainWindow::select_file);
    file_layout->addWidget(select_file_btn_);
    main_layout->addLayout(file_layout);
}

void MainWindow::build_parameter_section(QVBoxLayout* main_layout) {
    auto* params_widget = new QWidget();
    auto* params_layout = new layout::FlowLayout(params_widget, 0, 8, 6);
    const auto& ranges = config::param_ranges();

    const auto add_spin = [&](const QString& label, const std::string& range_key, double scale,
                              int width, const QString& suffix, int step, int value,
                              void (MainWindow::*slot)(int)) {
        const auto& range = ranges.at(range_key);
        auto* spin = new QSpinBox();
        spin->setRange(static_cast<int>(range.low * scale), static_cast<int>(range.high * scale));
        spin->setValue(value);
        if (step) {
            spin->setSingleStep(step);
        }
        connect(spin, QOverload<int>::of(&QSpinBox::valueChanged), this, slot);
        spin->setFixedWidth(width);
        params_layout->addWidget(build_spin_group(label, spin, suffix));
        return spin;
    };

    similarity_spinbox_ =
        add_spin("Similarity:", "similarity_threshold", 100, 50, "%", 1,
                 static_cast<int>(std::nearbyint(similarity_threshold_ * 100)),
                 &MainWindow::on_similarity_changed);
    time_spinbox_ = add_spin("Timeout:", "time_threshold", 1, 50, "", 0,
                             static_cast<int>(std::nearbyint(time_threshold_)),
                             &MainWindow::on_time_changed);
    chunk_size_spinbox_ = add_spin("Chunk:", "chunk_size", 1, 60, "", 50, chunk_size_,
                                   &MainWindow::on_chunk_size_changed);

    const int param_control_height = similarity_spinbox_->sizeHint().height();
    auto* window_width_widget = new QWidget();
    auto* window_width_layout = new QHBoxLayout(window_width_widget);
    window_width_layout->setContentsMargins(0, 0, 0, 0);
    window_width_layout->setSpacing(4);
    window_width_layout->addWidget(new QLabel("Win%:"));
    const auto& win_range = ranges.at("candidate_window_width_percent");
    candidate_window_width_slider_ = new QSlider(Qt::Horizontal);
    candidate_window_width_slider_->setRange(static_cast<int>(win_range.low),
                                             static_cast<int>(win_range.high));
    candidate_window_width_slider_->setSingleStep(10);
    candidate_window_width_slider_->setPageStep(10);
    candidate_window_width_slider_->setValue(candidate_window_width_percent_);
    connect(candidate_window_width_slider_, &QSlider::valueChanged, this,
            &MainWindow::on_candidate_window_width_changed);
    candidate_window_width_slider_->setFixedWidth(120);
    candidate_window_width_slider_->setFixedHeight(param_control_height);
    window_width_layout->addWidget(candidate_window_width_slider_);
    candidate_window_width_value_label_ =
        new QLabel(QString("%1%").arg(candidate_window_width_percent_));
    candidate_window_width_value_label_->setFixedWidth(40);
    window_width_layout->addWidget(candidate_window_width_value_label_);
    params_layout->addWidget(window_width_widget);

    always_on_top_checkbox_ = new QCheckBox("Always on top");
    always_on_top_checkbox_->setChecked(always_on_top_enabled_);
    connect(always_on_top_checkbox_, &QCheckBox::checkStateChanged, this,
            &MainWindow::on_always_on_top_changed);
    params_layout->addWidget(always_on_top_checkbox_);
    main_layout->addWidget(params_widget);
}

void MainWindow::build_content_section(QVBoxLayout* main_layout) {
    auto* content_splitter = new QSplitter(Qt::Vertical);
    content_splitter->setChildrenCollapsible(false);
    content_splitter->addWidget(build_input_pane());
    content_splitter->addWidget(build_result_pane());
    content_splitter->setStretchFactor(0, 1);
    content_splitter->setStretchFactor(1, 1);
    main_layout->addWidget(content_splitter, 1);
}

QWidget* MainWindow::build_input_pane() {
    auto* input_widget = new QWidget();
    auto* input_layout = new QVBoxLayout(input_widget);
    input_layout->setContentsMargins(0, 0, 0, 0);
    input_layout->setSpacing(6);
    auto* header = new QHBoxLayout();
    header->addWidget(new QLabel("Input Text:"));
    header->addStretch();
    text_b_length_label_ = new QLabel("Length: 0");
    header->addWidget(text_b_length_label_);
    input_layout->addLayout(header);
    text_b_edit_ = new QTextEdit();
    text_b_edit_->setPlaceholderText("Type or paste text to match...");
    connect(text_b_edit_, &QTextEdit::textChanged, this, &MainWindow::on_text_b_changed);
    text_b_edit_->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
    input_layout->addWidget(text_b_edit_, 1);
    match_button_ = new QPushButton("Match Now");
    connect(match_button_, &QPushButton::clicked, this, &MainWindow::manual_match);
    auto* button_row = new QHBoxLayout();
    button_row->addStretch();
    button_row->addWidget(match_button_);
    input_layout->addLayout(button_row);
    return input_widget;
}

QWidget* MainWindow::build_result_pane() {
    auto* result_widget = new QWidget();
    auto* result_layout = new QVBoxLayout(result_widget);
    result_layout->setContentsMargins(0, 0, 0, 0);
    result_layout->setSpacing(6);
    auto* result_header_layout = new QHBoxLayout();
    result_header_layout->addWidget(new QLabel("Match Result:"));
    result_header_layout->addStretch();
    auto_paste_checkbox_ = new QCheckBox("Auto paste");
    auto_paste_checkbox_->setChecked(auto_paste_enabled_);
    connect(auto_paste_checkbox_, &QCheckBox::checkStateChanged, this,
            &MainWindow::on_auto_paste_changed);
    result_header_layout->addWidget(auto_paste_checkbox_);
    copy_button_ = new QPushButton("Copy Result");
    connect(copy_button_, &QPushButton::clicked, this, &MainWindow::manual_copy_text_c);
    result_header_layout->addWidget(copy_button_);
    result_layout->addLayout(result_header_layout);
    result_text_edit_ = new QTextEdit();
    result_text_edit_->setReadOnly(true);
    result_text_edit_->setPlaceholderText("Matched text will appear here...");
    result_text_edit_->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
    result_layout->addWidget(result_text_edit_, 1);
    return result_widget;
}

void MainWindow::build_status_bar(QVBoxLayout* main_layout) {
    auto* status_bar_layout = new QHBoxLayout();
    status_bar_layout->setContentsMargins(0, 0, 0, 0);
    status_bar_layout->setSpacing(8);
    status_label_ = new QLabel("Status: Waiting for input...");
    status_label_->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
    status_bar_layout->addWidget(status_label_, 1);
    clipboard_state_label_ = new QLabel();
    clipboard_state_label_->setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Preferred);
    status_bar_layout->addWidget(clipboard_state_label_, 0);
    main_layout->addLayout(status_bar_layout);
}

void MainWindow::move_to_desktop_right() {
    QScreen* screen = QGuiApplication::primaryScreen();
    if (!screen) {
        return;
    }
    const QRect available_rect = screen->availableGeometry();
    const int right_margin = config_.window.right_margin;
    const int x = available_rect.right() - width() - right_margin;
    const int y = available_rect.top() + std::max(0, (available_rect.height() - height()) / 2);
    move(std::max(available_rect.left(), x), y);
}

void MainWindow::update_clipboard_state_label() {
    if (!clipboard_state_label_) {
        return;
    }
    if (clipboard_monitor_ && clipboard_monitor_->is_active()) {
        clipboard_state_label_->setText(QString::fromUtf8("● Auto-monitoring clipboard"));
        clipboard_state_label_->setStyleSheet("color: #15803d; font-weight: 600;");
        return;
    }
    clipboard_state_label_->setText(QString::fromUtf8("● Clipboard monitor stopped"));
    clipboard_state_label_->setStyleSheet("color: #6b7280; font-weight: 600;");
}

void MainWindow::setup_clipboard_monitor() {
    clipboard_monitor_ =
        new clipboard::ClipboardMonitor(config_.runtime.clipboard_poll_interval, this);
    connect(clipboard_monitor_, &clipboard::ClipboardMonitor::text_detected, this,
            &MainWindow::on_clipboard_text);
    clipboard_monitor_->start();
    update_clipboard_state_label();
}

void MainWindow::copy_text_c_to_clipboard(const std::u32string& text_c) {
    if (text_c.empty()) {
        return;
    }
    if (clipboard_monitor_) {
        clipboard_monitor_->set_clipboard_text(text_c, true);
        return;
    }
    if (auto* clipboard = QApplication::clipboard()) {
        clipboard->setText(QString::fromStdU32String(text_c));
    }
}

void MainWindow::select_file() {
    const QString default_dir =
        last_directory_.isEmpty() ? QApplication::applicationDirPath() : last_directory_;
    const QString file_path = QFileDialog::getOpenFileName(
        this, "Select Text File", default_dir, "Text Files (*.txt);;Markdown Files (*.md)");
    if (!file_path.isEmpty()) {
        const QString file_dir = QFileInfo(file_path).absolutePath();
        last_directory_ = file_dir;
        QSettings settings("Cotcher", "TextMatcher");
        settings.setValue("last_directory", file_dir);
        load_file(file_path);
    }
}

bool MainWindow::load_file(const QString& file_path) {
    try {
        text_a_content_ = encoding::read_text_file(file_path.toStdWString());
        const QString file_name = QFileInfo(file_path).fileName();
        file_path_label_->setText(QString("Reference Text: %1").arg(file_name));
        status_label_->setText("Status: File loaded successfully");
        return true;
    } catch (const std::exception& error) {
        QMessageBox::critical(this, "Error",
                              QString("Failed to read file: %1").arg(error.what()));
        status_label_->setText("Status: File load failed");
        return false;
    }
}

void MainWindow::on_text_b_changed() {
    update_text_b_length();
    match_debounce_timer_.start();
}

void MainWindow::update_text_b_length() {
    const std::u32string text_b = text_b_edit_->toPlainText().toStdU32String();
    text_b_length_label_->setText(QString("Length: %1").arg(text_b.size()));
}

void MainWindow::schedule_rematch() {
    if (text_a_content_.empty()) {
        return;
    }
    if (!text_b_edit_) {
        return;
    }
    if (strip(text_b_edit_->toPlainText().toStdU32String()).empty()) {
        return;
    }
    match_debounce_timer_.start();
}

void MainWindow::on_similarity_changed(int value) {
    similarity_threshold_ = value / 100.0;
    schedule_rematch();
}

void MainWindow::on_time_changed(int value) {
    time_threshold_ = value;
    schedule_rematch();
}

void MainWindow::on_chunk_size_changed(int value) {
    chunk_size_ = value;
    schedule_rematch();
}

void MainWindow::on_candidate_window_width_changed(int value) {
    candidate_window_width_percent_ = value;
    if (candidate_window_width_value_label_) {
        candidate_window_width_value_label_->setText(QString("%1%").arg(value));
    }
    schedule_rematch();
}

void MainWindow::apply_always_on_top(bool enabled) {
    Qt::WindowFlags flags = windowFlags();
    if (enabled) {
        flags |= Qt::WindowStaysOnTopHint;
    } else {
        flags &= ~Qt::WindowStaysOnTopHint;
    }
    setWindowFlags(flags);
}

void MainWindow::on_always_on_top_changed(Qt::CheckState state) {
    always_on_top_enabled_ = state == Qt::Checked;
    apply_always_on_top(always_on_top_enabled_);
    show();
}

void MainWindow::on_auto_paste_changed(Qt::CheckState state) {
    auto_paste_enabled_ = state == Qt::Checked;
}

void MainWindow::on_clipboard_text(const QString& text) {
    text_b_edit_->setPlainText(text);
}

void MainWindow::delayed_match() {
    match_from_editor(false);
}

void MainWindow::manual_match() {
    match_from_editor(true);
}

void MainWindow::match_from_editor(bool warn) {
    const std::u32string text_b = strip(text_b_edit_->toPlainText().toStdU32String());
    if (text_b.empty()) {
        if (warn) {
            QMessageBox::warning(this, "Warning", "Please enter text to match first!");
        }
        return;
    }
    if (text_a_content_.empty()) {
        if (warn) {
            QMessageBox::warning(this, "Warning", "Please select a reference text file first!");
        }
        return;
    }
    perform_match(text_b);
}

void MainWindow::perform_match(const std::u32string& text_b) {
    if (shutting_down_) {
        return;
    }
    if (match_in_flight_) {
        pending_text_b_ = text_b;
        return;
    }
    start_match(text_b);
}

void MainWindow::start_match(const std::u32string& text_b) {
    match_in_flight_ = true;
    status_label_->setText("Status: Matching...");
    match_pool_.start(new MatchTask(match_signals_, text_a_content_, text_b,
                                    similarity_threshold_, time_threshold_, chunk_size_,
                                    candidate_window_width_percent_ / 100.0));
}

void MainWindow::on_match_finished(const ui::MatchTaskResultPtr& result) {
    match_in_flight_ = false;
    if (shutting_down_) {
        return;
    }
    if (pending_text_b_) {
        const std::u32string pending = *pending_text_b_;
        pending_text_b_.reset();
        start_match(pending);
        return;
    }
    if (!result->outcome) {
        QMessageBox::critical(this, "Error",
                              QString("Matching failed:\n%1").arg(result->error.c_str()));
        status_label_->setText("Status: Match failed");
        return;
    }
    apply_match_outcome(*result->outcome);
}

void MainWindow::apply_match_outcome(const matcher::MatchOutcome& outcome) {
    try {
        // If Cotcher itself is active the paste would land in our own read-only
        // result pane, so only the clipboard-monitor path may paste.
        const bool paste_requested = auto_paste_enabled_ && !isActiveWindow();
        const auto presentation = controller::present(
            outcome, similarity_threshold_, paste_requested,
            [this](const std::u32string& text) { copy_text_c_to_clipboard(text); },
            []() { return paste::auto_paste(); });
        result_text_edit_->setPlainText(QString::fromStdU32String(presentation.result_text));
        if (presentation.matched) {
            highlight_common_parts(outcome.text_b, outcome.match);
        }
        status_label_->setText(QString::fromStdString(presentation.status_text));
    } catch (const std::exception& error) {
        logging::logf(LOGGER, logging::Level::Error, "Failed to render the match result: %s",
                      error.what());
        QMessageBox::critical(this, "Error", QString("Matching failed:\n%1").arg(error.what()));
        status_label_->setText("Status: Match failed");
    }
}

void MainWindow::highlight_common_parts(const std::u32string& text_b,
                                        const std::u32string& text_c) {
    QTextCursor cursor = result_text_edit_->textCursor();
    cursor.select(QTextCursor::Document);
    cursor.setCharFormat(QTextCharFormat());

    QTextCharFormat format_red;
    format_red.setForeground(QColor("red"));
    format_red.setFontWeight(QFont::Bold);

    const auto b_words = text::extract_highlight_tokens(text_b);
    const std::u32string text_c_lower = ascii_lower(text::normalize_apostrophes(text_c));
    for (const auto& word : b_words) {
        const std::u32string word_lower = ascii_lower(word);
        std::size_t start_pos = 0;
        while ((start_pos = text_c_lower.find(word_lower, start_pos)) != std::u32string::npos) {
            const int start = static_cast<int>(start_pos);
            const int end = start + static_cast<int>(word.size());
            if (text::is_word_boundary(text_c, start, end)) {
                // QTextCursor counts UTF-16 code units, not UTF-32 code points.
                const int cursor_start =
                    static_cast<int>(QString::fromStdU32String(text_c.substr(0, start)).size());
                const int cursor_length = static_cast<int>(
                    QString::fromStdU32String(text_c.substr(start, word.size())).size());
                cursor.setPosition(cursor_start);
                cursor.movePosition(QTextCursor::Right, QTextCursor::KeepAnchor, cursor_length);
                cursor.setCharFormat(format_red);
            }
            ++start_pos;
        }
    }
}

void MainWindow::manual_copy_text_c() {
    const std::u32string text_c = result_text_edit_->toPlainText().toStdU32String();
    if (!text_c.empty()) {
        copy_text_c_to_clipboard(text_c);
        status_label_->setText("Status: Copied to clipboard");
    } else {
        QMessageBox::warning(this, "Warning", "There is no content to copy!");
    }
}

void MainWindow::closeEvent(QCloseEvent* event) {
    match_debounce_timer_.stop();
    if (clipboard_monitor_) {
        clipboard_monitor_->stop();
        update_clipboard_state_label();
    }
    shutting_down_ = true;
    disconnect(match_signals_, &MatchSignals::finished, this, &MainWindow::on_match_finished);
    match_pool_.clear();
    match_pool_.waitForDone();
    event->accept();
}

}  // namespace ui