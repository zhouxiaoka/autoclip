use tauri::{
    menu::{MenuBuilder, MenuItem},
    tray::TrayIconBuilder,
    AppHandle, Manager,
};

struct TrayLabels([MenuItem<tauri::Wry>; 6]);

fn labels(language: &str) -> [&'static str; 6] {
    match language {
        "zh" => ["显示主窗口", "隐藏主窗口", "启动后端服务", "停止后端服务", "重启后端服务", "退出应用"],
        "zh-TW" => ["顯示主視窗", "隱藏主視窗", "啟動後端服務", "停止後端服務", "重啟後端服務", "結束應用程式"],
        "ja" => ["ウィンドウを表示", "ウィンドウを隠す", "サービスを開始", "サービスを停止", "サービスを再起動", "終了"],
        "ko" => ["창 표시", "창 숨기기", "서비스 시작", "서비스 중지", "서비스 다시 시작", "종료"],
        "es" => ["Mostrar ventana", "Ocultar ventana", "Iniciar servicio", "Detener servicio", "Reiniciar servicio", "Salir"],
        "pt" => ["Mostrar janela", "Ocultar janela", "Iniciar serviço", "Parar serviço", "Reiniciar serviço", "Sair"],
        "ru" => ["Показать окно", "Скрыть окно", "Запустить сервис", "Остановить сервис", "Перезапустить сервис", "Выйти"],
        "fr" => ["Afficher la fenêtre", "Masquer la fenêtre", "Démarrer le service", "Arrêter le service", "Redémarrer le service", "Quitter"],
        "id" => ["Tampilkan jendela", "Sembunyikan jendela", "Mulai layanan", "Hentikan layanan", "Mulai ulang layanan", "Keluar"],
        "tr" => ["Pencereyi göster", "Pencereyi gizle", "Hizmeti başlat", "Hizmeti durdur", "Hizmeti yeniden başlat", "Çıkış"],
        "vi" => ["Hiện cửa sổ", "Ẩn cửa sổ", "Khởi động dịch vụ", "Dừng dịch vụ", "Khởi động lại dịch vụ", "Thoát"],
        "de" => ["Fenster anzeigen", "Fenster ausblenden", "Dienst starten", "Dienst stoppen", "Dienst neu starten", "Beenden"],
        "it" => ["Mostra finestra", "Nascondi finestra", "Avvia servizio", "Arresta servizio", "Riavvia servizio", "Esci"],
        "pl" => ["Pokaż okno", "Ukryj okno", "Uruchom usługę", "Zatrzymaj usługę", "Uruchom usługę ponownie", "Zakończ"],
        "th" => ["แสดงหน้าต่าง", "ซ่อนหน้าต่าง", "เริ่มบริการ", "หยุดบริการ", "รีสตาร์ทบริการ", "ออก"],
        "nl" => ["Venster tonen", "Venster verbergen", "Service starten", "Service stoppen", "Service herstarten", "Afsluiten"],
        "uk" => ["Показати вікно", "Сховати вікно", "Запустити сервіс", "Зупинити сервіс", "Перезапустити сервіс", "Вийти"],
        "hi" => ["विंडो दिखाएं", "विंडो छिपाएं", "सेवा शुरू करें", "सेवा रोकें", "सेवा पुनः प्रारंभ करें", "बंद करें"],
        "ar" => ["إظهار النافذة", "إخفاء النافذة", "بدء الخدمة", "إيقاف الخدمة", "إعادة تشغيل الخدمة", "إنهاء"],
        "fa" => ["نمایش پنجره", "پنهان کردن پنجره", "شروع سرویس", "توقف سرویس", "راه‌اندازی دوباره سرویس", "خروج"],
        _ => ["Show window", "Hide window", "Start service", "Stop service", "Restart service", "Quit"],
    }
}

#[tauri::command]
pub fn set_tray_language(app: AppHandle, language: String) -> Result<(), String> {
    let state = app.try_state::<TrayLabels>().ok_or("Tray is unavailable")?;
    for (item, text) in state.0.iter().zip(labels(&language)) {
        item.set_text(text).map_err(|e| e.to_string())?;
    }
    // macOS app-menu Quit title tracks the same language switch.
    crate::quit_guard::set_app_quit_language(&app, &language)?;
    Ok(())
}

pub fn setup_system_tray(app: &AppHandle) -> Result<(), Box<dyn std::error::Error>> {
    // 创建菜单项
    let show = MenuItem::with_id(app, "show", "Show window", true, None::<&str>)?;
    let hide = MenuItem::with_id(app, "hide", "Hide window", true, None::<&str>)?;
    let separator = MenuItem::with_id(app, "separator1", "", false, None::<&str>)?;
    let start_backend =
        MenuItem::with_id(app, "start_backend", "Start service", true, None::<&str>)?;
    let stop_backend = MenuItem::with_id(app, "stop_backend", "Stop service", true, None::<&str>)?;
    let restart_backend =
        MenuItem::with_id(app, "restart_backend", "Restart service", true, None::<&str>)?;
    let separator2 = MenuItem::with_id(app, "separator2", "", false, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;

    // 构建菜单
    let menu = MenuBuilder::new(app)
        .item(&show)
        .item(&hide)
        .item(&separator)
        .item(&start_backend)
        .item(&stop_backend)
        .item(&restart_backend)
        .item(&separator2)
        .item(&quit)
        .build()?;

    app.manage(TrayLabels([show, hide, start_backend, stop_backend, restart_backend, quit]));

    // 创建托盘图标
    let _tray = TrayIconBuilder::with_id("main-tray")
        .icon(app.default_window_icon().unwrap().clone())
        .menu(&menu)
        .on_menu_event(move |app, event| {
            match event.id.as_ref() {
                "show" => {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.show();
                        let _ = window.set_focus();
                    }
                }
                "hide" => {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.hide();
                    }
                }
                "start_backend" => {
                    // 启动后端服务（放到后台线程避免阻塞菜单事件主线程）
                    let handle = app.app_handle().clone();
                    std::thread::spawn(move || {
                        let backend_manager = handle.state::<crate::BackendManager>();
                        match backend_manager.start(handle.clone()) {
                            Ok(_) => {
                                println!("后端服务启动成功");
                            }
                            Err(e) => {
                                eprintln!("后端服务启动失败: {}", e);
                            }
                        }
                    });
                }
                "stop_backend" => {
                    // 停止后端服务（若有任务在跑，交由 QuitGuard 二次确认，避免误触中断制作）
                    crate::quit_guard::handle_backend_action_click(app, "stop_backend");
                }
                "restart_backend" => {
                    // 重启后端服务（若有任务在跑，交由 QuitGuard 二次确认，避免误触中断制作）
                    crate::quit_guard::handle_backend_action_click(app, "restart_backend");
                }
                _ => {}
            }
        })
        .build(app)?;

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::labels;

    #[test]
    fn all_21_ui_locales_have_native_tray_labels() {
        let en = labels("en");
        assert_eq!(en[0], "Show window");
        assert_eq!(en[5], "Quit");

        let non_english = [
            "zh", "zh-TW", "ja", "ko", "es", "pt", "ru", "fr", "id", "tr", "vi", "de", "it",
            "pl", "th", "nl", "uk", "hi", "ar", "fa",
        ];
        assert_eq!(non_english.len(), 20);
        for lang in non_english {
            let localized = labels(lang);
            assert_ne!(localized, en, "locale {lang} must not fall back to English tray labels");
            for item in localized {
                assert!(!item.trim().is_empty(), "locale {lang} has empty tray label");
            }
        }
    }
}
