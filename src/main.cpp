#include <filesystem>
#include <string>

#include <QApplication>
#include <QIcon>
#include <QString>

#include "config.hpp"
#include "main_window.hpp"
#include "paths.hpp"

int main(int argc, char* argv[]) {
    config::configure_logging();
    QApplication app(argc, argv);
    app.setStyle("Fusion");
    // Prefer a raster icon: a deployed build may not carry Qt's SVG image
    // plugin, and a null QIcon would leave the window iconless with no error.
    for (const char* icon_name : {"icon.ico", "icon.icns", "icon.svg"}) {
        const auto icon_path = paths::resolve_asset_path(std::string("assets/") + icon_name);
        if (!std::filesystem::exists(icon_path)) {
            continue;
        }
        const QIcon app_icon(QString::fromStdWString(icon_path.wstring()));
        if (!app_icon.isNull()) {
            app.setWindowIcon(app_icon);
            break;
        }
    }
    ui::MainWindow window;
    window.show();
    return app.exec();
}