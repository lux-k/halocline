from flask import Flask, send_from_directory, request, redirect, url_for, flash, get_flashed_messages
import json
import paho.mqtt.client as mqtt
import time
import math
from datetime import datetime, timezone

app = Flask(__name__)
app.secret_key = "super secret key"

stored_weather = {}

MQTT = False

if MQTT:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect("video", 1883, 60)
    client.loop_start()

def publish(topic = "", payload = ""):
    global client
    global MQTT
    if MQTT:
        result = client.publish(topic, payload, qos=0, retain=True)

@app.route("/save", methods=["POST"])
def save():
    global stored_weather
    data_dict = request.form.to_dict(flat=True)
    del data_dict["PASSKEY"]

    weather = {k: coerce(v) for k, v in data_dict.items()}
    stored_weather = weather
    stored_json = json.dumps(weather)    
    publish("sensors/weather", stored_json)
    return "OK"

@app.route("/current", methods=["GET"])
def current():
    global stored_weather
    return json.dumps(stored_weather)

@app.route("/curated", methods=["GET"])
def curated():
    global stored_weather
    cur = {}
    cur["outside-temp"] = stored_weather["tempf"]
    cur["outside-humidity"] = stored_weather["humidity"]
    if "temp1f" in stored_weather:
        cur["incubator1-temp"] = stored_weather["temp1f"]
        cur["incubator1-humidity"] = stored_weather["humidity1"]
    if "temp2f" in stored_weather:
        cur["incubator2-temp"] = stored_weather["temp2f"]
        cur["incubator2-humidity"] = stored_weather["humidity2"]
    if "temp8f" in stored_weather:
        cur["spotteds"] = stored_weather["temp8f"]
    if "temp7f" in stored_weather:
        cur["hottub"] = stored_weather["temp7f"]

    return json.dumps(cur)

@app.route("/wunderground/current", methods=["GET"])
def wunderground_current():
    global stored_weather
    cur = {}
 
    units = request.args["units"]

    cur["country"] = "US"
    cur["epoch"] = int(datetime.now(timezone.utc).timestamp())
    cur["humidity"] = stored_weather["humidity"]
    cur["lat"] = None
    cur["lon"] = None
    cur["neighborhood"] = "Blackwood, NJ"
    cur["obsTimeUtc"] = datetime.strptime(stored_weather["dateutc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    cur["obsTimeLocal"] = datetime.strptime(stored_weather["dateutc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(None).strftime("%Y-%m-%d %H:%M:%S")
    cur["qcStatus"] = 1
    cur["realtimeFrequency"] = stored_weather["interval"] / 60
    cur["softwareType"] = stored_weather["stationtype"]
    cur["solarRadiation"] = stored_weather["solarradiation"]
    cur["stationID"] = request.args["stationId"]
    cur["uv"] = stored_weather["uv"]
    cur["winddir"] = stored_weather["winddir"]

    #now we get to unit specific stuff
    spec = {}
    if "tempf" in stored_weather and units == "e":
        #want english, have english
        spec["temp"] = stored_weather["tempf"] # F
        spec["dewpt"] = CtoF(calculate_dew_point(FtoC(spec["temp"]), cur["humidity"])) # F
        spec["elev"] = None # feet
        spec["heatIndex"] = calculate_heat_index(spec["temp"], cur["humidity"]) # F
        spec["precipRate"] = stored_weather["rainratein"] # in
        spec["precipTotal"] = stored_weather["dailyrainin"] # in/day
        spec["pressure"] = stored_weather["baromrelin"] #inches hg
        spec["windGust"] = stored_weather["windgustmph"]  #mph
        spec["windSpeed"] = stored_weather["windspeedmph"] #mph
        spec["windChill"] = calculate_wind_chill(spec["temp"], spec["windSpeed"]) # F
        cur["imperial"] = spec
    elif "tempc" in stored_weather and units == "e":
        #want english, have metric
        cur["imperial"] = spec
    elif "tempf" in stored_weather and units == "m":
        #want metric, have english
        spec["temp"] = FtoC(stored_weather["tempf"]) # C
        spec["dewpt"] = calculate_dew_point(spec["temp"], cur["humidity"]) # C
        spec["elev"] = None # feet
        spec["heatIndex"] = FtoC(calculate_heat_index(stored_weather["tempf"], cur["humidity"])) # F
        spec["precipRate"] = INtoMM(stored_weather["rainratein"]) # in
        spec["precipTotal"] = INtoMM(stored_weather["dailyrainin"]) # in/day
        spec["pressure"] = INHGtoMB(stored_weather["baromrelin"]) #inches hg
        spec["windGust"] = MiPHtoKMH(stored_weather["windgustmph"])  #mph
        spec["windSpeed"] = MiPHtoKMH(stored_weather["windspeedmph"]) #mph
        spec["windChill"] = FtoC(calculate_wind_chill(stored_weather["tempf"], spec["windSpeed"])) # F
        cur["metric"] = spec       
    elif "tempc" in stored_weather and units == "m":
        #want metric, have metric
        cur["metric"] = spec
 
    return json.dumps({"observations": [cur]})

def MBtoINHG(mb):
    return mb * 0.02953
    
def MiPHtoKMH(miph):
    return round(miph * 1.609344, 2)

def INHGtoMB(inch):
    return round(inch * 33.8637526, 2)

def INtoMM(inch):
    return round(inch * 25.4, 2)
    
def FtoC(f):
    return round((f - 32) / 1.8, 2)

def CtoF(c):
    return round((c * 1.8) + 32, 2)

def calculate_wind_chill(temp_f: float, wind_mph: float) -> float:
    """
    Calculates Wind Chill Index in Fahrenheit.
    temp_f: Temperature in Fahrenheit (must be <= 50°F)
    wind_mph: Wind speed in miles per hour (must be > 3.0 mph)
    """
    # Wind chill only applies if temp is <= 50°F and wind speed is > 3 mph
    if temp_f <= 50.0 and wind_mph > 3.0:
        v_factor = wind_mph ** 0.16
        wind_chill = 35.74 + (0.6215 * temp_f) - (35.75 * v_factor) + (0.4275 * temp_f * v_factor)
        return round(wind_chill, 1)
    
    # Return original temperature if thresholds are not met
    return round(temp_f, 2)
    
def calculate_heat_index(temp_f: float, rh: float) -> float:
    """
    Calculates Heat Index in Fahrenheit using NWS Rothfusz equations.
    temp_f: Temperature in Fahrenheit (>= 80°F for full equation)
    rh: Relative Humidity as a percentage (0 to 100)
    """
    # 1. Steady-state formula for cool/mild conditions
    hi = 0.5 * (temp_f + 61.0 + ((temp_f - 68.0) * 1.2) + (rh * 0.094))
    
    # If the average of HI and Temp is below 80°F, use this simple formula
    if ((hi + temp_f) / 2) < 80.0:
        return round(hi, 2)

    # 2. Full Rothfusz Regression
    c1, c2, c3 = -42.379, 2.04901523, 10.14333127
    c4, c5, c6 = -0.22475541, -0.00683783, -0.05481717
    c7, c8, c9 = 0.00122874, 0.00085282, -0.00000199

    hi = (c1 + (c2 * temp_f) + (c3 * rh) + (c4 * temp_f * rh) + 
          (c5 * (temp_f ** 2)) + (c6 * (rh ** 2)) + (c7 * (temp_f ** 2) * rh) + 
          (c8 * temp_f * (rh ** 2)) + (c9 * (temp_f ** 2) * (rh ** 2)))

    # 3. Adjustment for low humidity (RH < 13%) and high temperature (80-112°F)
    if (rh < 13) and (80 <= temp_f <= 112):
        adjustment = ((13 - rh) / 4) * ((17 - abs(temp_f - 95.)) / 17) ** 0.5
        hi -= adjustment

    # 4. Adjustment for high humidity (RH > 85%) and temperature (80-87°F)
    elif (rh > 85) and (80 <= temp_f <= 87):
        adjustment = ((rh - 85) / 10) * ((87 - temp_f) / 5)
        hi += adjustment

    return round(hi, 2)

def calculate_dew_point(temp_c: float, rh: float) -> float:
    """
    Calculates dew point in Celsius using the Magnus-Tetens Formula.
    temp_c: Temperature in Celsius
    rh: Relative Humidity as a percentage (0 to 100)
    """
    # Constant coefficients
    a = 17.625
    b = 243.04
    
    # Calculate intermediate gamma value
    gamma = ((a * temp_c) / (b + temp_c)) + math.log(rh / 100.0)
    
    # Calculate dew point
    dew_point = (b * gamma) / (a - gamma)
    return round(dew_point, 2)


def coerce(v):
    try:
        if "." in v:
            return float(v)
        else:
            return int(v)
    except:
        return v

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=4545)
	