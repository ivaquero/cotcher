#pragma once

#include <memory>
#include <optional>
#include <string>

#include <QMainWindow>
#include <QObject>
#include <QRunnable>
#include <QString>
#include <QThreadPool>
#include <QTimer>

#include "clipboard_monitor.hpp"
#include "config.hpp"
#include "matcher.hpp"

class QCheckBox;
class QLabel;
class QPushButton;
class QSlider;
class QSpinBox;
class QTextEdit;
class QVBoxLayout;

namespace ui {

struct MatchTaskResult {
    std::optional<matcher::MatchOutcome> outcome;
    std::string error;
};
using MatchTaskResultPtr = std::shared_ptr<MatchTaskResult>;

// Signal carrier for MatchTask, which cannot own signals as a QRunnable.
// Deliberately unparented: a run in flight outlives the window.
class MatchSignals : public QObject {
    Q_OBJECT
public:
signals:
    void finished(const ui::MatchTaskResultPtr& result);
};

class MatchTask : public QRunnable {
public:
    MatchTask(MatchSignals* carrier, std::u32string text_a, std::u32string text_b,
              double similarity_threshold, double time_threshold, int chunk_size,
              double window_width_scale);
    void run() override;

private:
    MatchSignals* signals_;
    std::u32string text_a_;
    std::u32string text_b_;
    double similarity_threshold_;
    double time_threshold_;
    int chunk_size_;
    double window_width_scale_;
};

class MainWindow : public QMainWindow {
    Q_OBJECT

public:
    MainWindow();
    ~MainWindow() override;

protected:
    void closeEvent(QCloseEvent* event) override;

private:
    void init_ui();
    void build_file_section(QVBoxLayout* main_layout);
    void build_parameter_section(QVBoxLayout* main_layout);
    void build_content_section(QVBoxLayout* main_layout);
    QWidget* build_input_pane();
    QWidget* build_result_pane();
    void build_status_bar(QVBoxLayout* main_layout);
    void move_to_desktop_right();
    void update_clipboard_state_label();
    void setup_clipboard_monitor();
    void copy_text_c_to_clipboard(const std::u32string& text_c);
    void select_file();
    bool load_file(const QString& file_path);
    void on_text_b_changed();
    void update_text_b_length();
    void schedule_rematch();
    void on_similarity_changed(int value);
    void on_time_changed(int value);
    void on_chunk_size_changed(int value);
    void on_candidate_window_width_changed(int value);
    void apply_always_on_top(bool enabled);
    void on_always_on_top_changed(Qt::CheckState state);
    void on_auto_paste_changed(Qt::CheckState state);
    void on_clipboard_text(const QString& text);
    void delayed_match();
    void manual_match();
    void match_from_editor(bool warn);
    void perform_match(const std::u32string& text_b);
    void start_match(const std::u32string& text_b);
    void on_match_finished(const ui::MatchTaskResultPtr& result);
    void apply_match_outcome(const matcher::MatchOutcome& outcome);
    void highlight_common_parts(const std::u32string& text_b, const std::u32string& text_c);
    void manual_copy_text_c();

    std::u32string text_a_content_;
    config::AppConfig config_;
    double similarity_threshold_;
    double time_threshold_;
    int chunk_size_;
    int candidate_window_width_percent_;
    bool auto_paste_enabled_;
    bool always_on_top_enabled_;
    QString last_directory_;
    QTimer match_debounce_timer_;
    QThreadPool match_pool_;
    MatchSignals* match_signals_;
    bool match_in_flight_ = false;
    std::optional<std::u32string> pending_text_b_;
    bool shutting_down_ = false;

    clipboard::ClipboardMonitor* clipboard_monitor_ = nullptr;

    QLabel* file_path_label_ = nullptr;
    QPushButton* select_file_btn_ = nullptr;
    QSpinBox* similarity_spinbox_ = nullptr;
    QSpinBox* time_spinbox_ = nullptr;
    QSpinBox* chunk_size_spinbox_ = nullptr;
    QSlider* candidate_window_width_slider_ = nullptr;
    QLabel* candidate_window_width_value_label_ = nullptr;
    QCheckBox* always_on_top_checkbox_ = nullptr;
    QLabel* text_b_length_label_ = nullptr;
    QTextEdit* text_b_edit_ = nullptr;
    QPushButton* match_button_ = nullptr;
    QCheckBox* auto_paste_checkbox_ = nullptr;
    QPushButton* copy_button_ = nullptr;
    QTextEdit* result_text_edit_ = nullptr;
    QLabel* status_label_ = nullptr;
    QLabel* clipboard_state_label_ = nullptr;
};

}  // namespace ui

Q_DECLARE_METATYPE(ui::MatchTaskResultPtr)