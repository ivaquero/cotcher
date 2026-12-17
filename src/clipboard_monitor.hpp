#pragma once

#include <chrono>
#include <string>

#include <QObject>
#include <QString>
#include <QTimer>

namespace clipboard {

// Polls the system clipboard on the main thread; reading it from a worker
// thread is not safe, and the poll cost is a string compare.
class ClipboardMonitor : public QObject {
    Q_OBJECT

public:
    explicit ClipboardMonitor(double monitor_interval = 500, QObject* parent = nullptr);

    void start();
    void stop();
    bool is_active() const { return timer_.isActive(); }
    bool set_clipboard_text(const std::u32string& text, bool suppress_next_detect = true);

    // Suppression state machine; public so white-box tests can pin it.
    std::u32string suppressed_text;
    double suppressed_until = 0.0;
    bool is_suppressed_text(const std::u32string& text);

    int monitor_interval;
    std::u32string last_text;

signals:
    void text_detected(const QString& text);

private:
    void poll_clipboard();

    QTimer timer_;
};

}  // namespace clipboard