# Falls a ball for one second of game time: godot --headless --script main.gd
extends SceneTree

func _init():
	var ball := Vector2(0, 0)
	var speed := Vector2(3, 0)
	for i in 60:
		speed.y += 9.8 / 60
		ball += speed / 60
	print("hello from ", OS.get_environment("NAME"), " ", Engine.get_version_info().string, ", the ball is at ", ball.snapped(Vector2(0.01, 0.01)))
	quit()
