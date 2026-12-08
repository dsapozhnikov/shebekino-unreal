#pragma once
#include "CoreMinimal.h"
#include "GameFramework/Character.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/HUD.h"
#include "CityData.h"
#include "Quarter.generated.h"

class ACityView;
UCLASS()
class AQuarterGameMode : public AGameModeBase
{
    GENERATED_BODY()
public:
    AQuarterGameMode();
    virtual void InitGame(const FString& MapName,const FString& Options,FString& ErrorMessage) override;
    FCityWalk Walk;
    UPROPERTY() TObjectPtr<ACityView> View;
    int32 StartStop=0;
};
UCLASS()
class AQuarterCharacter : public ACharacter
{
    GENERATED_BODY()
public:
    AQuarterCharacter();
    virtual void BeginPlay() override;
    virtual void Tick(float DeltaSeconds) override;
    virtual void SetupPlayerInputComponent(UInputComponent* Input) override;
    bool Guide=false;
    int32 Selected=0;
    int32 CurrentStop=0;
    int32 NearbyDoor=INDEX_NONE;
    int32 PageSize() const;
    void ToggleGuide();
    void Select(int32 Delta);
    void Visit(int32 Index);
    void Use();
private:
    void BeginRouteCheck();
    TArray<FVector2D> RoutePoints;
    int32 RouteIndex=INDEX_NONE;
    double RouteMeters=0;
    FVector2D Axis=FVector2D::ZeroVector;
    float DoorCooldown=0;
    void MoveTo(const FVector& Feet,float Yaw);
    void Forward(float V) { Axis.X=V; }
    void Side(float V) { Axis.Y=V; }
    void TurnStick(float V);
    void LookStick(float V);
    void Next(); void Prev(); void PageNext(); void PagePrev();
};
UCLASS()
class AQuarterHUD : public AHUD
{
    GENERATED_BODY()
public:
    virtual void DrawHUD() override;
    virtual void NotifyHitBoxClick(FName BoxName) override;
};
