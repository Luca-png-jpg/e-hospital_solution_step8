#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <SPI.h>
#include <MFRC522.h>
#include <DHT.h>

// ========================
// Configuration Parameters
// ========================
const char* WIFI_SSID = "ZTE_FD6C6E";
const char* WIFI_PASSWORD = "IoT-DT20";

const char* MQTT_BROKER = "broker.hivemq.com";
const int MQTT_PORT = 1883;

// Domain identifiers (must match the Digital Replicas in MongoDB)
const char* DEVICE_ID = "NODEMCU_01";
const char* PATIENT_ID = "PAT001";
const char* ROOM_NUMBER = "101";

// Pin definitions (NodeMCU ESP8266)
#define DHT_PIN       D4    // GPIO2
#define DHT_TYPE      DHT11
#define RFID_RST_PIN  D1    // GPIO5
#define RFID_SS_PIN   D2    // GPIO4

// Non-blocking intervals (milliseconds)
const unsigned long VITALS_INTERVAL_MS = 10000;       // Publish DHT11 every 10s
const unsigned long RFID_COOLDOWN_MS = 3000;          // Ignore repeated scans for 3s
const unsigned long MQTT_RECONNECT_INTERVAL_MS = 5000;

// ========================
// Global Objects & State
// ========================
WiFiClient wifiClient;
PubSubClient mqttClient(wifiClient);
DHT dht(DHT_PIN, DHT_TYPE);
MFRC522 rfid(RFID_SS_PIN, RFID_RST_PIN);

unsigned long lastVitalsPublish = 0;
unsigned long lastRfidPublish = 0;
unsigned long lastReconnectAttempt = 0;

char tempTopic[96];
char humTopic[96];
char rfidTopic[64];

// ========================
// Helper Functions
// ========================
void setupTopics() {
  snprintf(tempTopic, sizeof(tempTopic), "hospital/patient/%s/vitals/temperature", PATIENT_ID);
  snprintf(humTopic, sizeof(humTopic), "hospital/patient/%s/vitals/humidity", PATIENT_ID);
  snprintf(rfidTopic, sizeof(rfidTopic), "hospital/%s/rfid", ROOM_NUMBER);
}

void connectWiFi() {
  Serial.print("Connecting to WiFi: ");
  Serial.println(WIFI_SSID);

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }

  Serial.println("\nWiFi connected");
  Serial.print("IP address: ");
  Serial.println(WiFi.localIP());
}

bool reconnectMQTT() {
  String clientId = "NodeMCU_" + String(ESP.getChipId(), HEX) + "_" + String(random(0xffff), HEX);
  Serial.print("Connecting to MQTT broker as ");
  Serial.print(clientId);
  Serial.print("... ");

  if (mqttClient.connect(clientId.c_str())) {
    Serial.println("connected!");
    return true;
  } else {
    Serial.print("failed, rc=");
    Serial.println(mqttClient.state());
    return false;
  }
}

void readAndPublishVitals() {
  float humidity = dht.readHumidity();
  float temperature = dht.readTemperature();  // Raw Celsius value, no offset

  if (isnan(humidity) || isnan(temperature)) {
    Serial.println("Warning: failed to read from DHT11 sensor");
    return;
  }

  char payload[96];

  // Publish raw temperature
  snprintf(payload, sizeof(payload), "{\"device_id\":\"%s\",\"value\":%.1f}", DEVICE_ID, temperature);
  if (mqttClient.publish(tempTopic, payload)) {
    Serial.print("[VITALS] Published to ");
    Serial.print(tempTopic);
    Serial.print(" -> ");
    Serial.println(payload);
  } else {
    Serial.println("Error: failed to publish temperature");
  }

  // Publish raw humidity
  snprintf(payload, sizeof(payload), "{\"device_id\":\"%s\",\"value\":%.1f}", DEVICE_ID, humidity);
  if (mqttClient.publish(humTopic, payload)) {
    Serial.print("[VITALS] Published to ");
    Serial.print(humTopic);
    Serial.print(" -> ");
    Serial.println(payload);
  } else {
    Serial.println("Error: failed to publish humidity");
  }
}

String readRfidUid() {
  String uid = "";
  for (byte i = 0; i < rfid.uid.size; i++) {
    if (rfid.uid.uidByte[i] < 0x10) {
      uid += "0";
    }
    uid += String(rfid.uid.uidByte[i], HEX);
  }
  uid.toUpperCase();
  return uid;
}

void checkAndPublishRfid() {
  unsigned long now = millis();
  if (now - lastRfidPublish < RFID_COOLDOWN_MS) {
    return;
  }

  if (!rfid.PICC_IsNewCardPresent() || !rfid.PICC_ReadCardSerial()) {
    return;
  }

  String uid = readRfidUid();
  lastRfidPublish = now;

  // Halt PICC and stop encryption to prepare for the next scan
  rfid.PICC_HaltA();
  rfid.PCD_StopCrypto1();

  if (mqttClient.publish(rfidTopic, uid.c_str())) {
    Serial.print("[RFID] Published to ");
    Serial.print(rfidTopic);
    Serial.print(" -> ");
    Serial.println(uid);
  } else {
    Serial.println("Error: failed to publish RFID tag");
  }
}

// ========================
// Arduino Lifecycle
// ========================
void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\n--- E-Hospital NodeMCU Starting ---");

  randomSeed(micros());
  setupTopics();

  dht.begin();
  SPI.begin();
  rfid.PCD_Init();
  Serial.println("DHT11 and MFRC522 initialized");

  connectWiFi();
  mqttClient.setServer(MQTT_BROKER, MQTT_PORT);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWiFi();
  }

  unsigned long now = millis();

  if (!mqttClient.connected()) {
    if (now - lastReconnectAttempt >= MQTT_RECONNECT_INTERVAL_MS) {
      lastReconnectAttempt = now;
      reconnectMQTT();
    }
    return;
  }

  mqttClient.loop();

  // 1. Check RFID reader continuously
  checkAndPublishRfid();

  // 2. Read and publish DHT11 vitals periodically
  if (now - lastVitalsPublish >= VITALS_INTERVAL_MS) {
    lastVitalsPublish = now;
    readAndPublishVitals();
  }
}