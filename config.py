import json
import os

class Config:
    def __init__(self):
        self.config_file = "config.json"
        self.default_config = {
            "token": "YOUR_BOT_TOKEN_HERE",
            "channel_id": 0,
            "tracked_users": [],
            "prefix": "!",
            "enable_logging": True
        }
        self.load_config()
    
    def load_config(self):
        if not os.path.exists(self.config_file):
            self.save_config()
            print(f"Создан файл конфигурации: {self.config_file}")
            print("Пожалуйста, заполните его перед запуском бота!")
            exit(1)
        
        with open(self.config_file, 'r', encoding='utf-8') as f:
            self.config = json.load(f)
    
    def save_config(self):
        with open(self.config_file, 'w', encoding='utf-8') as f:
            json.dump(self.config, f, indent=4, ensure_ascii=False)
    
    def get(self, key):
        return self.config.get(key, self.default_config.get(key))
    
    def set(self, key, value):
        self.config[key] = value
        self.save_config()

config = Config()
